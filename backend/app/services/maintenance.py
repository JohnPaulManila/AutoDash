import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import ensure_utc
from app.models import Document, Organization, StepRun, WorkflowRun
from app.services.documents.storage import LocalStorage
from app.services.documents.extract import storage

logger = logging.getLogger(__name__)


def apply_retention(session: Session, organization: Organization, files: LocalStorage | None = None) -> None:
    files = files or storage()
    now = datetime.now(UTC)
    file_cutoff = now - timedelta(days=organization.files_retention_days)
    output_cutoff = now - timedelta(days=organization.outputs_retention_days)
    log_cutoff = now - timedelta(days=organization.logs_retention_days)

    documents = session.scalars(select(Document).where(Document.organization_id == organization.id)).all()
    for document in documents:
        if ensure_utc(document.created_at) >= file_cutoff:
            continue
        for key in (document.storage_key, document.text_storage_key):
            if key:
                try:
                    files.delete(key)
                except Exception:
                    logger.exception("Could not delete stored file")
        session.delete(document)

    runs = session.scalars(
        select(WorkflowRun).where(
            WorkflowRun.organization_id == organization.id,
            WorkflowRun.finished_at.is_not(None),
        )
    ).all()
    for run in runs:
        if ensure_utc(run.finished_at) >= output_cutoff:
            continue
        run.context = {}
        run.trigger_event = {}

    steps = session.scalars(
        select(StepRun).where(StepRun.organization_id == organization.id, StepRun.finished_at.is_not(None))
    ).all()
    for step in steps:
        if ensure_utc(step.finished_at) >= log_cutoff:
            continue
        step.output = None
        step.error_message = None
