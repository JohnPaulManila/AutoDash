from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.redact import redact
from app.db.session import bind_tenant
from app.models import AuditEvent


def record_audit(
    session: Session,
    *,
    organization_id,
    actor_user_id,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> None:
    bind_tenant(session, organization_id, actor_user_id)
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=redact(details or {}),
            ip_address=ip_address,
            created_at=datetime.now(UTC),
        )
    )
