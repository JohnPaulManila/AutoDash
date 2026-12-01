import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, text

from app.core.config import get_settings
from app.core.time import ensure_utc
from app.db.session import SessionLocal, bind_tenant
from app.models import OAuthState, ScheduledJob, WorkflowRun
from app.services.workflows.service import _next_cron, start_run

logger = logging.getLogger(__name__)


def dispatch_due_schedules() -> int:
    now = datetime.now(UTC)
    session = SessionLocal()
    try:
        rows = _due_rows(session, now)
    finally:
        session.close()
    dispatched = 0
    for job_id, organization_id in rows:
        owned = SessionLocal()
        try:
            bind_tenant(owned, organization_id)
            if _fire_schedule(owned, job_id, organization_id, now):
                dispatched += 1
        except Exception:
            logger.exception("Could not dispatch schedule", extra={"job_id": str(job_id)})
            owned.rollback()
        finally:
            owned.close()
    return dispatched


def _due_rows(session, now: datetime):
    if session.get_bind().dialect.name == "postgresql":
        return session.execute(text("SELECT id, organization_id FROM due_scheduled_job_ids(:now)"), {"now": now}).all()
    return session.execute(
        select(ScheduledJob.id, ScheduledJob.organization_id).where(
            ScheduledJob.enabled.is_(True),
            ScheduledJob.next_run_at <= now,
        )
    ).all()


def _fire_schedule(session, job_id, organization_id, now: datetime) -> bool:
    job = session.scalar(
        select(ScheduledJob).where(
            ScheduledJob.id == job_id,
            ScheduledJob.organization_id == organization_id,
            ScheduledJob.enabled.is_(True),
        )
    )
    if job is None or ensure_utc(job.next_run_at) > now:
        return False
    due_at = ensure_utc(job.next_run_at)
    following = _next_cron(job.cron, job.timezone, due_at)
    job.last_run_at = now
    job.next_run_at = following
    from app.models import Organization, Workflow

    organization = session.get(Organization, organization_id)
    workflow = session.scalar(
        select(Workflow).where(Workflow.id == job.workflow_id, Workflow.organization_id == organization_id)
    )
    if organization is None or workflow is None or workflow.status != "enabled":
        job.enabled = False
        session.commit()
        return False
    key = f"schedule:{workflow.id}:{due_at.isoformat()}"
    session.commit()
    start_run(
        session,
        organization=organization,
        workflow=workflow,
        user_id=None,
        trigger_type="schedule",
        payload={"scheduled_for": due_at.isoformat()},
        idempotency_key=key,
        ip=None,
    )
    return True


def requeue_orphaned_runs() -> None:
    cutoff = datetime.now(UTC) - timedelta(minutes=get_settings().orphan_run_minutes)
    _requeue(cutoff, stale=False)


def recover_stale_runs() -> None:
    cutoff = datetime.now(UTC) - timedelta(minutes=get_settings().stale_run_minutes)
    _requeue(cutoff, stale=True)


def _requeue(cutoff: datetime, *, stale: bool) -> None:
    session = SessionLocal()
    try:
        if session.get_bind().dialect.name == "postgresql":
            function = "stale_workflow_run_ids" if stale else "orphaned_workflow_run_ids"
            rows = session.execute(text(f"SELECT id, organization_id FROM {function}(:cutoff)"), {"cutoff": cutoff}).all()
        else:
            status = "running" if stale else "queued"
            column = WorkflowRun.updated_at if stale else WorkflowRun.created_at
            rows = session.execute(
                select(WorkflowRun.id, WorkflowRun.organization_id).where(
                    WorkflowRun.status == status,
                    column < cutoff,
                )
            ).all()
    finally:
        session.close()

    for run_id, organization_id in rows:
        owned = SessionLocal()
        try:
            bind_tenant(owned, organization_id)
            run = owned.scalar(
                select(WorkflowRun).where(WorkflowRun.id == run_id, WorkflowRun.organization_id == organization_id)
            )
            if run is None:
                continue
            if stale:
                if run.recovery_count >= 3:
                    run.status = "failed"
                    run.outcome = "failed"
                    run.error_message = "The run was interrupted too many times"
                    run.finished_at = datetime.now(UTC)
                    owned.commit()
                    continue
                run.recovery_count += 1
                run.status = "queued"
                owned.commit()
            from app.services.workflows.jobs import enqueue_workflow_run

            enqueue_workflow_run(run.id, organization_id)
        except Exception:
            logger.exception("Could not recover workflow run", extra={"run_id": str(run_id)})
            owned.rollback()
        finally:
            owned.close()


def purge_oauth_states() -> None:
    session = SessionLocal()
    try:
        session.execute(delete(OAuthState).where(OAuthState.expires_at < datetime.now(UTC)))
        session.commit()
    finally:
        session.close()
