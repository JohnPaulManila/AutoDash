import hashlib
import secrets
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from croniter import croniter
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import ScheduledJob, UsageRecord, Workflow, WorkflowRun, WorkflowStep, WorkflowVersion
from app.services.audit import record_audit
from app.services.workflows.definition import RUNNABLE_TRIGGERS, parse_definition, sanitize_context
from app.services.workflows.handlers import HANDLERS
from app.services.workflows.templates import TEMPLATES


def create_workflow(session: Session, *, organization, user, name: str, description: str | None, definition: dict, ip: str | None) -> Workflow:
    parsed = parse_definition(definition)
    workflow = Workflow(
        organization_id=organization.id,
        name=name.strip(),
        description=description,
        status="draft",
        owner_user_id=user.id,
        draft_definition=parsed.dump(),
    )
    session.add(workflow)
    session.flush()
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="workflow.created",
        resource_type="workflow",
        resource_id=str(workflow.id),
        details={"name": workflow.name},
        ip_address=ip,
    )
    return workflow


def create_from_template(session: Session, *, organization, user, template_key: str, ip: str | None) -> Workflow:
    template = TEMPLATES.get(template_key)
    if template is None:
        raise AppError(404, "Workflow template was not found")
    if not template["ready"]:
        raise AppError(400, "This workflow template is not available yet")
    return create_workflow(
        session,
        organization=organization,
        user=user,
        name=template["name"],
        description=template["summary"],
        definition=template["definition"],
        ip=ip,
    )


def update_workflow(session: Session, workflow: Workflow, *, name: str | None, description: str | None, definition: dict | None) -> None:
    if name is not None:
        workflow.name = name.strip()
    if description is not None:
        workflow.description = description
    if definition is not None:
        workflow.draft_definition = parse_definition(definition).dump()
    workflow.updated_at = datetime.now(UTC)


def enable_workflow(session: Session, workflow: Workflow, *, user, ip: str | None) -> str | None:
    definition = parse_definition(workflow.draft_definition)
    if definition.trigger.type not in RUNNABLE_TRIGGERS:
        raise AppError(400, "This trigger is not available yet")
    for step in definition.steps:
        if step.action not in HANDLERS:
            raise AppError(400, f"Action '{step.action}' is not available yet")

    current = session.scalar(select(func.max(WorkflowVersion.version_number)).where(WorkflowVersion.workflow_id == workflow.id))
    version = WorkflowVersion(
        organization_id=workflow.organization_id,
        workflow_id=workflow.id,
        version_number=(current or 0) + 1,
        definition=definition.dump(),
        published_by=user.id,
        published_at=datetime.now(UTC),
    )
    session.add(version)
    session.flush()
    for position, step in enumerate(definition.steps):
        session.add(
            WorkflowStep(
                organization_id=workflow.organization_id,
                workflow_id=workflow.id,
                workflow_version_id=version.id,
                position=position,
                step_key=step.key,
                step_type=step.type,
                action=step.action,
                config=step.config,
                timeout_seconds=step.timeout_seconds,
                on_failure=step.on_failure,
                max_attempts=step.max_attempts,
            )
        )
    workflow.current_version_id = version.id
    workflow.status = "enabled"
    workflow.updated_at = datetime.now(UTC)
    issued_secret = _sync_trigger(session, workflow, definition)
    record_audit(
        session,
        organization_id=workflow.organization_id,
        actor_user_id=user.id,
        action="workflow.enabled",
        resource_type="workflow",
        resource_id=str(workflow.id),
        details={"version": version.version_number},
        ip_address=ip,
    )
    return issued_secret


def disable_workflow(session: Session, workflow: Workflow, *, user, ip: str | None) -> None:
    workflow.status = "disabled"
    workflow.updated_at = datetime.now(UTC)
    job = session.scalar(select(ScheduledJob).where(ScheduledJob.workflow_id == workflow.id))
    if job is not None:
        job.enabled = False
    record_audit(
        session,
        organization_id=workflow.organization_id,
        actor_user_id=user.id,
        action="workflow.disabled",
        resource_type="workflow",
        resource_id=str(workflow.id),
        ip_address=ip,
    )


def rotate_webhook_secret(session: Session, workflow: Workflow) -> str:
    definition = parse_definition(workflow.draft_definition)
    if definition.trigger.type != "webhook":
        raise AppError(400, "This workflow does not use a webhook trigger")
    secret = _store_webhook_secret(workflow)
    return secret


def start_run(
    session: Session,
    *,
    organization,
    workflow: Workflow,
    user_id,
    trigger_type: str,
    payload: dict,
    idempotency_key: str | None,
    ip: str | None,
) -> WorkflowRun:
    if organization.status != "active":
        raise AppError(403, "This organization is suspended")
    if workflow.status != "enabled" or workflow.current_version_id is None:
        raise AppError(409, "Enable the workflow before running it")
    context = sanitize_context(payload)
    _consume_quota(session, organization)
    run = WorkflowRun(
        organization_id=organization.id,
        workflow_id=workflow.id,
        workflow_version_id=workflow.current_version_id,
        status="queued",
        trigger_type=trigger_type,
        trigger_event={"type": trigger_type},
        context=context,
        idempotency_key=idempotency_key,
        initiated_by_user_id=user_id,
    )
    session.add(run)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        existing = _existing_run(session, organization.id, idempotency_key)
        if existing is None:
            raise AppError(409, "This run was already submitted") from exc
        return existing
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=user_id,
        action="workflow_run.started",
        resource_type="workflow_run",
        resource_id=str(run.id),
        details={"workflow_id": str(workflow.id), "trigger_type": trigger_type},
        ip_address=ip,
    )
    session.commit()
    from app.services.workflows.jobs import enqueue_workflow_run

    enqueue_workflow_run(run.id, organization.id)
    session.refresh(run)
    return run


def decide_approval(session: Session, *, approval, run: WorkflowRun, user, decision: str, note: str | None) -> None:
    if approval.status != "pending" or run.status != "waiting_approval":
        raise AppError(409, "This approval is no longer pending")
    now = datetime.now(UTC)
    approval.status = decision
    approval.decided_by_user_id = user.id
    approval.note = note
    approval.decided_at = now
    from app.models import StepRun

    step = session.get(StepRun, approval.step_run_id)
    if decision == "rejected":
        if step is not None:
            step.status = "failed"
            step.error_message = "Approval was rejected"
            step.finished_at = now
        run.status = "failed"
        run.outcome = "approval_rejected"
        run.error_message = "Approval was rejected"
        run.finished_at = now
        record_audit(
            session,
            organization_id=run.organization_id,
            actor_user_id=user.id,
            action="approval.rejected",
            resource_type="approval",
            resource_id=str(approval.id),
            details={"workflow_run_id": str(run.id)},
        )
        session.commit()
        return

    if step is not None:
        step.status = "succeeded"
        step.finished_at = now
        step.output = {"status": "approved"}
    run.status = "queued"
    record_audit(
        session,
        organization_id=run.organization_id,
        actor_user_id=user.id,
        action="approval.approved",
        resource_type="approval",
        resource_id=str(approval.id),
        details={"workflow_run_id": str(run.id)},
    )
    session.commit()
    from app.services.workflows.jobs import enqueue_workflow_run

    enqueue_workflow_run(run.id, run.organization_id)


def _sync_trigger(session: Session, workflow: Workflow, definition) -> str | None:
    job = session.scalar(select(ScheduledJob).where(ScheduledJob.workflow_id == workflow.id))
    if definition.trigger.type != "schedule":
        if job is not None:
            job.enabled = False
    else:
        cron = definition.trigger.config["cron"]
        timezone = definition.trigger.config.get("timezone", "UTC")
        nxt = _next_cron(cron, timezone, datetime.now(UTC))
        if job is None:
            session.add(
                ScheduledJob(
                    organization_id=workflow.organization_id,
                    workflow_id=workflow.id,
                    cron=cron,
                    timezone=timezone,
                    enabled=True,
                    next_run_at=nxt,
                )
            )
        else:
            job.cron = cron
            job.timezone = timezone
            job.enabled = True
            job.next_run_at = nxt
    if definition.trigger.type != "webhook":
        return None
    if workflow.webhook_secret_hash:
        return None
    return _store_webhook_secret(workflow)


def _store_webhook_secret(workflow: Workflow) -> str:
    secret = secrets.token_urlsafe(32)
    workflow.webhook_secret_hash = hashlib.sha256(secret.encode("utf-8")).hexdigest()
    workflow.webhook_secret_hint = f"{secret[:4]}…{secret[-4:]}"
    return secret


def _next_cron(cron: str, timezone: str, after: datetime) -> datetime:
    base = after.astimezone(ZoneInfo(timezone))
    nxt = croniter(cron, base).get_next(datetime)
    if nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=ZoneInfo(timezone))
    return nxt.astimezone(UTC)


def _consume_quota(session: Session, organization) -> None:
    period = datetime.now(UTC).date().replace(day=1)
    row = session.scalar(
        select(UsageRecord).where(
            UsageRecord.organization_id == organization.id,
            UsageRecord.metric == "workflow_runs",
            UsageRecord.period_start == period,
        )
    )
    if row is None:
        row = UsageRecord(organization_id=organization.id, metric="workflow_runs", quantity=0, period_start=period)
        session.add(row)
        session.flush()
    if row.quantity >= organization.monthly_run_limit:
        raise AppError(429, "Monthly workflow run limit reached")
    row.quantity += 1


def _existing_run(session: Session, organization_id, idempotency_key: str | None):
    if not idempotency_key:
        return None
    return session.scalar(
        select(WorkflowRun).where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.idempotency_key == idempotency_key,
        )
    )
