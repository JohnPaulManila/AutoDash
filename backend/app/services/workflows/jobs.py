import logging
from uuid import UUID

from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.errors import TransientError
from app.db.session import SessionLocal, bind_tenant
from app.services.workflows.engine import execute_run

logger = logging.getLogger(__name__)


def run_workflow_job(run_id: UUID, organization_id: UUID, expected_status: str = "queued") -> None:
    session = SessionLocal()
    try:
        bind_tenant(session, organization_id)
        execute_run(session, run_id, organization_id, expected_status=expected_status)
    except OperationalError:
        session.rollback()
        raise
    except TransientError:
        session.rollback()
        raise
    except Exception:
        logger.exception("Workflow job failed", extra={"run_id": str(run_id)})
        session.rollback()
    finally:
        session.close()


def enqueue_workflow_run(run_id: UUID, organization_id: UUID, expected_status: str = "queued") -> None:
    if get_settings().task_eager:
        run_workflow_job(run_id, organization_id, expected_status)
        return
    from app.workers.tasks import execute_workflow_run

    execute_workflow_run.delay(str(run_id), str(organization_id), expected_status)


def enqueue_document(document_id: UUID, organization_id: UUID) -> None:
    if get_settings().task_eager:
        from app.services.documents.extract import process_document

        session = SessionLocal()
        try:
            bind_tenant(session, organization_id)
            process_document(session, document_id, organization_id)
            session.commit()
        except Exception:
            logger.exception("Document processing failed", extra={"document_id": str(document_id)})
            session.rollback()
        finally:
            session.close()
        return
    from app.workers.tasks import process_document_task

    process_document_task.delay(str(document_id), str(organization_id))
