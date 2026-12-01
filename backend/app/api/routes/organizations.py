from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, client_ip, get_current_user, get_tenant, require, require_active
from app.core.errors import AppError
from app.core.permissions import MemberRole, Permission
from app.db.session import get_db
from app.models import OrganizationMember, User
from app.schemas.api import MemberOut, MemberWrite, MembershipOut, OrganizationOut, RetentionWrite, RoleWrite
from app.services.accounts import add_member, change_role, list_memberships, remove_member, update_retention

router = APIRouter(prefix="/organizations")


def _member_out(db: Session, member: OrganizationMember) -> MemberOut:
    user = db.get(User, member.user_id)
    return MemberOut(user_id=member.user_id, email=user.email, full_name=user.full_name, role=member.role)


def _role(value: str) -> MemberRole:
    try:
        return MemberRole(value)
    except ValueError as exc:
        raise AppError(400, "Unknown role") from exc


@router.get("", response_model=list[MembershipOut])
def my_organizations(db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(get_current_user)]):
    rows = list_memberships(db, user.id)
    return [MembershipOut(organization=OrganizationOut.model_validate(org), role=member.role) for org, member in rows]


@router.get("/current", response_model=OrganizationOut)
def current_organization(ctx: Annotated[TenantContext, Depends(get_tenant)]):
    return ctx.organization


@router.patch("/current", response_model=OrganizationOut)
def update_current(
    body: RetentionWrite,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require(Permission.org_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    update_retention(
        db,
        actor=ctx.member,
        organization=ctx.organization,
        values=body.model_dump(),
        ip=client_ip(request),
    )
    return ctx.organization


@router.get("/members", response_model=list[MemberOut])
def list_members(
    ctx: Annotated[TenantContext, Depends(require(Permission.members_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    members = db.scalars(
        select(OrganizationMember)
        .where(OrganizationMember.organization_id == ctx.organization.id)
        .order_by(OrganizationMember.created_at)
    ).all()
    return [_member_out(db, member) for member in members]


@router.post("/members", response_model=MemberOut)
def create_member(
    body: MemberWrite,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.members_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    member, _user = add_member(
        db,
        actor=ctx.member,
        organization=ctx.organization,
        email=body.email,
        role=_role(body.role),
        ip=client_ip(request),
    )
    db.flush()
    return _member_out(db, member)


@router.patch("/members/{user_id}", response_model=MemberOut)
def update_member(
    user_id: UUID,
    body: RoleWrite,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.members_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    target = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization.id,
            OrganizationMember.user_id == user_id,
        )
    )
    if target is None:
        raise AppError(404, "Not found")
    change_role(
        db,
        actor=ctx.member,
        organization=ctx.organization,
        target=target,
        role=_role(body.role),
        ip=client_ip(request),
    )
    return _member_out(db, target)


@router.delete("/members/{user_id}")
def delete_member(
    user_id: UUID,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.members_manage))],
    db: Annotated[Session, Depends(get_db)],
):
    target = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == ctx.organization.id,
            OrganizationMember.user_id == user_id,
        )
    )
    if target is None:
        raise AppError(404, "Not found")
    remove_member(db, actor=ctx.member, organization=ctx.organization, target=target, ip=client_ip(request))
    return {"status": "ok"}
