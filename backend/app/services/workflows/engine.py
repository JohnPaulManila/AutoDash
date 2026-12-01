import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from sqlalchemy.exc import OperationalError

from app.core.errors import PermanentError, TransientError
from app.core.redact import redact
from app.models import StepRun, WorkflowRun, WorkflowVersion
from app.services.workflows.handlers import HANDLERS, StepContext, StepResult

logger = logging.getLogger(__name__)

_DONE = {"succeeded", "skipped"}


def execute_run(
    session: Session,
    run_id: UUID,
    organization_id: UUID,
    *,
    expected_status: str = "queued",
    handlers=None,
) -> None:
    handlers = handlers or HANDLERS
    now = datetime.now(UTC)
    claimed = session.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.status == expected_status,
        )
        .values(
            status="running",
            started_at=func.coalesce(WorkflowRun.started_at, now),
            updated_at=now,
        )
    )
    session.commit()
    if claimed.rowcount != 1:
        return

    run = session.scalar(
        select(WorkflowRun).where(
            WorkflowRun.id == run_id,
            WorkflowRun.organization_id == organization_id,
        )
    )
    if run is None:
        return
    try:
        _execute_claimed(session, run, handlers)
    except OperationalError:
        session.rollback()
        raise
    except Exception:
        logger.exception("Workflow run failed", extra={"run_id": str(run_id)})
        session.rollback()
        _mark_failed(session, run_id, organization_id, "The workflow run failed")


def _execute_claimed(session: Session, run: WorkflowRun, handlers) -> None:
    version = session.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.id == run.workflow_version_id,
            WorkflowVersion.organization_id == run.organization_id,
        )
    )
    if version is None:
        _fail_run(session, run, "Published workflow version is missing")
        return

    for step in version.definition.get("steps", []):
        outcome = _run_step(session, run, step, handlers)
        if outcome == "pause":
            return
        if outcome == "halt":
            break
        if outcome == "failed":
            return

    if run.status == "running":
        now = datetime.now(UTC)
        run.status = "succeeded"
        run.outcome = run.outcome or "completed"
        run.finished_at = now
        run.updated_at = now
        session.commit()


def _run_step(session: Session, run: WorkflowRun, step: dict, handlers) -> str:
    step_run = session.scalar(
        select(StepRun).where(
            StepRun.workflow_run_id == run.id,
            StepRun.step_key == step["key"],
        )
    )
    if step_run and step_run.status in _DONE:
        return "ok"
    if step_run and step_run.status == "waiting_approval":
        return "pause"

    if step_run is None:
        step_run = StepRun(
            organization_id=run.organization_id,
            workflow_run_id=run.id,
            step_key=step["key"],
            status="running",
            attempt=1,
        )
        session.add(step_run)
        session.flush()

    handler = handlers.get(step["action"])
    if handler is None:
        now = datetime.now(UTC)
        step_run.status = "failed"
        step_run.error_message = f"Action '{step['action']}' is not available"[:500]
        step_run.finished_at = now
        _fail_run(session, run, step_run.error_message)
        return "failed"

    max_attempts = int(step.get("max_attempts") or 1)
    on_failure = step.get("on_failure") or "fail"
    while True:
        now = datetime.now(UTC)
        step_run.status = "running"
        step_run.started_at = step_run.started_at or now
        try:
            result: StepResult = handler(
                StepContext(session=session, run=run, step=step, step_run=step_run)
            )
        except TransientError as exc:
            step_run.error_message = str(exc)[:500]
            if step_run.attempt < max_attempts:
                step_run.attempt += 1
                continue
            return _finish_failure(session, run, step_run, on_failure, str(exc))
        except PermanentError as exc:
            step_run.error_message = str(exc)[:500]
            return _finish_failure(session, run, step_run, "skip" if on_failure == "skip" else "fail", str(exc))
        except Exception:
            logger.exception("Step failed", extra={"step": step.get("key")})
            return _finish_failure(session, run, step_run, "fail", "The step failed")

        now = datetime.now(UTC)
        step_run.output = redact(result.output)
        step_run.finished_at = now
        run.updated_at = now
        if result.pause:
            step_run.status = "waiting_approval"
            run.status = "waiting_approval"
            session.commit()
            return "pause"
        step_run.status = "succeeded"
        if result.halt:
            run.outcome = "conditions_not_met"
            session.commit()
            return "halt"
        session.commit()
        return "ok"


def _finish_failure(session: Session, run: WorkflowRun, step_run: StepRun, on_failure: str, message: str) -> str:
    now = datetime.now(UTC)
    step_run.finished_at = now
    step_run.error_message = message[:500]
    run.updated_at = now
    if on_failure == "skip":
        step_run.status = "skipped"
        session.commit()
        return "ok"
    step_run.status = "failed"
    _fail_run(session, run, message)
    return "failed"


def _fail_run(session: Session, run: WorkflowRun, message: str) -> None:
    now = datetime.now(UTC)
    run.status = "failed"
    run.outcome = "failed"
    run.error_message = message[:2000]
    run.finished_at = now
    run.updated_at = now
    session.commit()


def _mark_failed(session: Session, run_id: UUID, organization_id: UUID, message: str) -> None:
    now = datetime.now(UTC)
    session.execute(
        update(WorkflowRun)
        .where(WorkflowRun.id == run_id, WorkflowRun.organization_id == organization_id)
        .values(
            status="failed",
            outcome="failed",
            error_message=message[:2000],
            finished_at=now,
            updated_at=now,
        )
    )
    session.commit()
