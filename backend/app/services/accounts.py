import re
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import ensure_utc
from app.core.errors import AppError
from app.core.permissions import MemberRole
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    new_refresh_token,
    verify_password,
)
from app.models import Organization, OrganizationMember, RefreshToken, User
from app.services.audit import record_audit

_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    slug = _SLUG.sub("-", name.lower()).strip("-")[:60]
    return slug or "org"


def register_account(session: Session, *, email: str, password: str, full_name: str, organization_name: str, ip: str | None):
    normalized = email.strip().lower()
    if session.scalar(select(User).where(User.email == normalized)):
        raise AppError(409, "An account with this email already exists")

    user = User(email=normalized, password_hash=hash_password(password), full_name=full_name.strip())
    organization = Organization(name=organization_name.strip(), slug=_unique_slug(session, organization_name))
    session.add(user)
    session.add(organization)
    session.flush()
    session.add(
        OrganizationMember(
            organization_id=organization.id,
            user_id=user.id,
            role=MemberRole.owner.value,
        )
    )
    refresh = _issue_refresh(session, user)
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="auth.register",
        resource_type="organization",
        resource_id=str(organization.id),
        ip_address=ip,
    )
    access, expires_in = create_access_token(str(user.id))
    return user, organization, access, refresh, expires_in


def login(session: Session, *, email: str, password: str, ip: str | None):
    normalized = email.strip().lower()
    user = session.scalar(select(User).where(User.email == normalized))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        if user is not None:
            _audit_memberships(session, user, "auth.login_failed", ip)
            session.commit()
        raise AppError(401, "Invalid email or password")
    refresh = _issue_refresh(session, user)
    _audit_memberships(session, user, "auth.login", ip)
    access, expires_in = create_access_token(str(user.id))
    return user, access, refresh, expires_in


def rotate_refresh(session: Session, raw_token: str):
    token_hash = hash_token(raw_token)
    row = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    now = datetime.now(UTC)
    if row is None or row.revoked_at is not None or ensure_utc(row.expires_at) <= now:
        raise AppError(401, "Invalid or expired session")
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "Invalid or expired session")
    row.revoked_at = now
    refresh = _issue_refresh(session, user)
    access, expires_in = create_access_token(str(user.id))
    return user, access, refresh, expires_in


def revoke_refresh(session: Session, raw_token: str) -> None:
    row = session.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token)))
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)


def list_memberships(session: Session, user_id):
    statement = (
        select(Organization, OrganizationMember)
        .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
        .where(OrganizationMember.user_id == user_id)
        .order_by(Organization.name)
    )
    return session.execute(statement).all()


def add_member(session: Session, *, actor: OrganizationMember, organization: Organization, email: str, role: MemberRole, ip: str | None):
    _guard_owner_grant(actor, role, None)
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise AppError(404, "No account uses that email")
    existing = session.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == organization.id,
            OrganizationMember.user_id == user.id,
        )
    )
    if existing is not None:
        raise AppError(409, "That person is already a member")
    member = OrganizationMember(organization_id=organization.id, user_id=user.id, role=role.value)
    session.add(member)
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=actor.user_id,
        action="member.added",
        resource_type="organization_member",
        resource_id=str(user.id),
        details={"role": role.value},
        ip_address=ip,
    )
    return member, user


def change_role(session: Session, *, actor: OrganizationMember, organization: Organization, target: OrganizationMember, role: MemberRole, ip: str | None):
    _guard_owner_grant(actor, role, target)
    if target.role == MemberRole.owner.value and role != MemberRole.owner:
        _require_remaining_owner(session, organization.id, target)
    target.role = role.value
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=actor.user_id,
        action="member.role_changed",
        resource_type="organization_member",
        resource_id=str(target.user_id),
        details={"role": role.value},
        ip_address=ip,
    )


def remove_member(session: Session, *, actor: OrganizationMember, organization: Organization, target: OrganizationMember, ip: str | None):
    if target.role == MemberRole.owner.value:
        if actor.role != MemberRole.owner.value:
            raise AppError(403, "Only an owner can remove another owner")
        _require_remaining_owner(session, organization.id, target)
    session.delete(target)
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=actor.user_id,
        action="member.removed",
        resource_type="organization_member",
        resource_id=str(target.user_id),
        ip_address=ip,
    )


def update_retention(session: Session, *, actor: OrganizationMember, organization: Organization, values: dict, ip: str | None):
    for field, value in values.items():
        setattr(organization, field, value)
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=actor.user_id,
        action="organization.retention_updated",
        resource_type="organization",
        resource_id=str(organization.id),
        details=values,
        ip_address=ip,
    )


def _guard_owner_grant(actor: OrganizationMember, role: MemberRole, target: OrganizationMember | None) -> None:
    if role == MemberRole.owner and actor.role != MemberRole.owner.value:
        raise AppError(403, "Only an owner can grant the owner role")
    if target is not None and target.role == MemberRole.owner.value and actor.role != MemberRole.owner.value:
        raise AppError(403, "Only an owner can change another owner's role")


def _require_remaining_owner(session: Session, organization_id, target: OrganizationMember) -> None:
    owners = session.scalar(
        select(func.count())
        .select_from(OrganizationMember)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role == MemberRole.owner.value,
        )
    )
    if owners <= 1:
        raise AppError(409, "The organization needs at least one owner")


def _unique_slug(session: Session, name: str) -> str:
    base = slugify(name)
    slug = base
    for _ in range(5):
        if session.scalar(select(Organization).where(Organization.slug == slug)) is None:
            return slug
        slug = f"{base[:54]}-{secrets.token_hex(3)}"
    raise AppError(409, "Could not create a unique organization address")


def _issue_refresh(session: Session, user: User) -> str:
    raw = new_refresh_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw),
            expires_at=datetime.now(UTC) + timedelta(days=get_settings().refresh_token_days),
        )
    )
    return raw


def _audit_memberships(session: Session, user: User, action: str, ip: str | None) -> None:
    memberships = session.scalars(select(OrganizationMember).where(OrganizationMember.user_id == user.id)).all()
    for membership in memberships:
        record_audit(
            session,
            organization_id=membership.organization_id,
            actor_user_id=user.id,
            action=action,
            resource_type="user",
            resource_id=str(user.id),
            ip_address=ip,
        )
