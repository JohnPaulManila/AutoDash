from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, require
from app.core.permissions import Permission
from app.db.session import get_db
from app.models import AuditEvent
from app.schemas.api import AuditOut

router = APIRouter(prefix="/audit-events")


@router.get("")
def list_audit_events(
    ctx: Annotated[TenantContext, Depends(require(Permission.audit_read))],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    filters = (AuditEvent.organization_id == ctx.organization.id,)
    total = db.scalar(select(func.count()).select_from(AuditEvent).where(*filters))
    rows = db.scalars(
        select(AuditEvent).where(*filters).order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [AuditOut.model_validate(row) for row in rows], "total": total or 0}
