from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, client_ip, require, require_active
from app.core.permissions import Permission
from app.db.session import get_db
from app.db.tenant import get_for_org
from app.models import Connection, EncryptedCredential
from app.schemas.api import ConnectionCreate, ConnectionOut, PromptWrite
from app.services.connections import ask_provider, create_ai_connection, disconnect
from app.services.microsoft365.oauth import finish_microsoft_login, start_microsoft_login

router = APIRouter(prefix="/connections")


def _out(db: Session, connection: Connection) -> ConnectionOut:
    hint = db.scalar(
        select(EncryptedCredential.hint).where(
            EncryptedCredential.connection_id == connection.id,
            EncryptedCredential.organization_id == connection.organization_id,
        )
    )
    details = connection.details or {}
    return ConnectionOut(
        id=connection.id,
        provider=connection.provider,
        display_name=connection.display_name,
        status=connection.status,
        external_account_id=connection.external_account_id,
        account_label=details.get("mail") if isinstance(details, dict) else None,
        hint=hint,
        created_at=connection.created_at,
    )


@router.get("")
def list_connections(
    ctx: Annotated[TenantContext, Depends(require(Permission.credentials_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.scalars(
        select(Connection).where(Connection.organization_id == ctx.organization.id).order_by(Connection.created_at.desc())
    ).all()
    return {"items": [_out(db, row) for row in rows]}


@router.post("/ai", response_model=ConnectionOut)
def create_ai(
    body: ConnectionCreate,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.credentials_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    connection = create_ai_connection(
        db,
        organization=ctx.organization,
        user=ctx.user,
        provider=body.provider,
        display_name=body.display_name,
        api_key=body.api_key,
        base_url=body.base_url,
        ip=client_ip(request),
    )
    return _out(db, connection)


@router.post("/{connection_id}/ask")
def ask(
    connection_id: UUID,
    body: PromptWrite,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.credentials_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    connection = get_for_org(db, Connection, ctx.organization.id, connection_id)
    return {"reply": ask_provider(db, connection, body.prompt)}


@router.delete("/{connection_id}")
def delete_connection(
    connection_id: UUID,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.credentials_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    connection = get_for_org(db, Connection, ctx.organization.id, connection_id)
    disconnect(db, connection, user=ctx.user, ip=client_ip(request))
    return {"status": "disconnected"}


@router.get("/microsoft/start")
def microsoft_start(
    ctx: Annotated[TenantContext, Depends(require_active(Permission.credentials_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    url = start_microsoft_login(db, organization=ctx.organization, user=ctx.user)
    return {"authorization_url": url}


@router.get("/microsoft/callback")
def microsoft_callback(
    db: Annotated[Session, Depends(get_db)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    location = finish_microsoft_login(db, code=code, state=state, error=error)
    return RedirectResponse(location, status_code=302)
