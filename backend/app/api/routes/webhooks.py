import hashlib
import hmac
from types import SimpleNamespace
from uuid import UUID

from typing import Annotated

from fastapi import APIRouter, Body, Header, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.rate_limit import webhook_limiter
from app.db.session import SessionLocal, bind_tenant
from app.models import Organization, Workflow
from app.services.workflows.service import start_run

router = APIRouter()


def _target(session: Session, workflow_id: UUID):
    if session.get_bind().dialect.name == "postgresql":
        row = session.execute(
            text(
                "SELECT id, organization_id, secret_hash, status FROM webhook_workflow(:workflow_id)"
            ),
            {"workflow_id": workflow_id},
        ).one_or_none()
        return row
    workflow = session.scalar(select(Workflow).where(Workflow.id == workflow_id))
    if workflow is None:
        return None
    return SimpleNamespace(
        id=workflow.id,
        organization_id=workflow.organization_id,
        secret_hash=workflow.webhook_secret_hash,
        status=workflow.status,
    )


@router.post("/webhooks/{workflow_id}")
def receive_webhook(
    workflow_id: UUID,
    request: Request,
    payload: Annotated[dict | None, Body()] = None,
    x_webhook_token: str | None = Header(default=None),
    idempotency_key: str | None = Header(default=None),
):
    if not webhook_limiter.allow(str(workflow_id)):
        raise AppError(429, "Too many webhook calls")
    session = SessionLocal()
    try:
        target = _target(session, workflow_id)
        supplied = hashlib.sha256((x_webhook_token or "").encode("utf-8")).hexdigest()
        if (
            target is None
            or not target.secret_hash
            or not hmac.compare_digest(supplied, target.secret_hash)
        ):
            raise AppError(401, "Invalid webhook token")
        if target.status != "enabled":
            raise AppError(409, "Workflow is not active")
        bind_tenant(session, target.organization_id)
        organization = session.get(Organization, target.organization_id)
        workflow = session.scalar(
            select(Workflow).where(Workflow.id == workflow_id, Workflow.organization_id == target.organization_id)
        )
        if organization is None or workflow is None:
            raise AppError(401, "Invalid webhook token")
        run = start_run(
            session,
            organization=organization,
            workflow=workflow,
            user_id=None,
            trigger_type="webhook",
            payload=payload or {},
            idempotency_key=idempotency_key,
            ip=request.client.host if request.client else None,
        )
        return {"run_id": str(run.id), "status": run.status}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
