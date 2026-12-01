from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import MemberRole, Permission, has_permission
from app.core.security import decode_access_token
from app.db.session import bind_tenant, get_db
from app.models import Organization, OrganizationMember, User

DbSession = Annotated[Session, Depends(get_db)]


@dataclass
class TenantContext:
    user: User
    organization: Organization
    member: OrganizationMember


_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)] = None,
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AppError(401, "Missing session")
    user_id = decode_access_token(credentials.credentials.strip())
    try:
        parsed = UUID(user_id)
    except ValueError as exc:
        raise AppError(401, "Invalid or expired session") from exc
    user = db.get(User, parsed)
    if user is None or not user.is_active:
        raise AppError(401, "Invalid or expired session")
    db.info["user_id"] = str(user.id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_tenant(
    db: DbSession,
    user: CurrentUser,
    x_organization_id: Annotated[str | None, Header()] = None,
) -> TenantContext:
    memberships = list(db.scalars(select(OrganizationMember).where(OrganizationMember.user_id == user.id)).all())
    if x_organization_id:
        try:
            organization_id = UUID(x_organization_id)
        except ValueError as exc:
            raise AppError(400, "X-Organization-Id must be a UUID") from exc
        member = next((item for item in memberships if item.organization_id == organization_id), None)
        if member is None:
            raise AppError(403, "You are not a member of this organization")
    elif len(memberships) == 1:
        member = memberships[0]
    elif not memberships:
        raise AppError(403, "You do not belong to an organization")
    else:
        raise AppError(400, "Send the X-Organization-Id header")
    organization = db.get(Organization, member.organization_id)
    if organization is None:
        raise AppError(403, "You are not a member of this organization")
    bind_tenant(db, organization.id, user.id)
    return TenantContext(user=user, organization=organization, member=member)


def require(permission: Permission):
    def dependency(ctx: Annotated[TenantContext, Depends(get_tenant)]) -> TenantContext:
        if not has_permission(MemberRole(ctx.member.role), permission):
            raise AppError(403, "You do not have permission for this action")
        return ctx

    return dependency


def require_active(permission: Permission):
    def dependency(ctx: Annotated[TenantContext, Depends(require(permission))]) -> TenantContext:
        if ctx.organization.status != "active":
            raise AppError(403, "This organization is suspended")
        return ctx

    return dependency


def client_ip(request) -> str | None:
    if request.client is None:
        return None
    return request.client.host
