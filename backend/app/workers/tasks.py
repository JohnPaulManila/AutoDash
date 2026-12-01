import logging
from uuid import UUID

from sqlalchemy.exc import OperationalError

from app.db.session import SessionLocal, bind_tenant
from app.models import Organization
from app.services.documents.extract import process_document
from app.services.maintenance import apply_retention
from app.services.workflows.jobs import run_workflow_job
from app.services.workflows.scheduler import (
    dispatch_due_schedules,
    purge_oauth_states,
    recover_stale_runs,
    requeue_orphaned_runs,
)
from app.workers.celery_app import celery_app
from sqlalchemy import select

logger = logging.getLogger(__name__)


@celery_app.task(name="workflows.execute", bind=True, max_retries=3)
def execute_workflow_run(self, run_id: str, organization_id: str, expected_status: str = "queued"):
    try:
        run_workflow_job(UUID(run_id), UUID(organization_id), expected_status)
    except OperationalError as exc:
        raise self.retry(exc=exc, countdown=min(60, 2 ** self.request.retries)) from exc


@celery_app.task(name="documents.process")
def process_document_task(document_id: str, organization_id: str):
    session = SessionLocal()
    try:
        bind_tenant(session, organization_id)
        process_document(session, UUID(document_id), UUID(organization_id))
        session.commit()
    except Exception:
        logger.exception("Document task failed", extra={"document_id": document_id})
        session.rollback()
    finally:
        session.close()


@celery_app.task(name="workflows.dispatch_due")
def dispatch_due():
    dispatch_due_schedules()


@celery_app.task(name="workflows.requeue_orphans")
def requeue_orphans():
    requeue_orphaned_runs()


@celery_app.task(name="workflows.recover_stale")
def recover_stale():
    recover_stale_runs()


@celery_app.task(name="workflows.purge_oauth_states")
def purge_states():
    purge_oauth_states()


@celery_app.task(name="maintenance.apply_retention")
def retention():
    session = SessionLocal()
    try:
        organizations = session.scalars(select(Organization)).all()
        identities = [(item.id,) for item in organizations]
    finally:
        session.close()
    for (organization_id,) in identities:
        owned = SessionLocal()
        try:
            bind_tenant(owned, organization_id)
            organization = owned.get(Organization, organization_id)
            if organization is not None:
                apply_retention(owned, organization)
                owned.commit()
        except Exception:
            logger.exception("Retention failed", extra={"organization_id": str(organization_id)})
            owned.rollback()
        finally:
            owned.close()
