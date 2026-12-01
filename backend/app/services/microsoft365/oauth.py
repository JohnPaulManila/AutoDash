import hashlib
import secrets
from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import ensure_utc
from app.core.errors import AppError
from app.db.session import bind_tenant
from app.models import Connection, OAuthState
from app.services.audit import record_audit
from app.services.connections import store_oauth_bundle

_SCOPES = "offline_access User.Read Mail.Read"


def start_microsoft_login(session: Session, *, organization, user) -> str:
    _require_entra()
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(32)
    session.add(
        OAuthState(
            state=state,
            organization_id=organization.id,
            user_id=user.id,
            provider="microsoft365",
            code_verifier=verifier,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        )
    )
    session.commit()
    return _authorize_url(state, verifier)


def finish_microsoft_login(session: Session, *, code: str | None, state: str | None, error: str | None) -> str:
    if error:
        return _frontend("microsoft=error&reason=denied")
    if not code or not state:
        return _frontend("microsoft=error&reason=expired")
    row = session.scalar(select(OAuthState).where(OAuthState.state == state, OAuthState.provider == "microsoft365"))
    now = datetime.now(UTC)
    if row is None or ensure_utc(row.expires_at) <= now:
        return _frontend("microsoft=error&reason=expired")
    verifier = row.code_verifier
    organization_id = row.organization_id
    user_id = row.user_id
    session.delete(row)
    session.commit()
    try:
        _require_entra()
        token = _exchange_code(code, verifier)
    except AppError:
        return _frontend("microsoft=error&reason=not_configured")
    except Exception:
        return _frontend("microsoft=error&reason=exchange_failed")
    if not token.get("refresh_token"):
        return _frontend("microsoft=error&reason=no_refresh")
    profile = _read_profile(token.get("access_token", ""))
    bind_tenant(session, organization_id, user_id)
    connection = Connection(
        organization_id=organization_id,
        provider="microsoft365",
        display_name=(profile or {}).get("displayName") or "Microsoft 365",
        status="connected",
        external_account_id=(profile or {}).get("id"),
        scopes=str(token.get("scope") or _SCOPES).split(),
        details={"mail": (profile or {}).get("mail") or (profile or {}).get("userPrincipalName")},
        created_by=user_id,
    )
    session.add(connection)
    session.flush()
    expires_in = int(token.get("expires_in") or 3600)
    store_oauth_bundle(
        session,
        connection,
        {
            "access_token": token.get("access_token"),
            "refresh_token": token.get("refresh_token"),
            "expires_at": (datetime.now(UTC) + timedelta(seconds=expires_in)).isoformat(),
        },
    )
    record_audit(
        session,
        organization_id=organization_id,
        actor_user_id=user_id,
        action="connection.microsoft_connected",
        resource_type="connection",
        resource_id=str(connection.id),
        details={"provider": "microsoft365"},
    )
    session.commit()
    return _frontend("microsoft=connected")


def refresh_microsoft_connection(session: Session, connection: Connection) -> dict:
    from app.services.connections import load_secret

    bundle = _loads(load_secret(session, connection))
    settings = get_settings()
    tenant = _tenant_segment(settings.entra_tenant)
    response = httpx.post(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data={
            "client_id": settings.entra_client_id,
            "client_secret": settings.entra_client_secret.get_secret_value(),
            "grant_type": "refresh_token",
            "refresh_token": bundle["refresh_token"],
            "scope": _SCOPES,
        },
        timeout=20,
    )
    if response.status_code != 200:
        raise AppError(400, "Microsoft 365 could not refresh the connection")
    payload = response.json()
    bundle["access_token"] = payload.get("access_token")
    if payload.get("refresh_token"):
        bundle["refresh_token"] = payload["refresh_token"]
    expires_in = int(payload.get("expires_in") or 3600)
    bundle["expires_at"] = (datetime.now(UTC) + timedelta(seconds=expires_in)).isoformat()
    store_oauth_bundle(session, connection, bundle)
    return bundle


def _authorize_url(state: str, verifier: str) -> str:
    settings = get_settings()
    challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    query = urlencode(
        {
            "client_id": settings.entra_client_id,
            "response_type": "code",
            "redirect_uri": settings.entra_redirect_uri,
            "response_mode": "query",
            "scope": _SCOPES,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    tenant = _tenant_segment(settings.entra_tenant)
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{query}"


def _exchange_code(code: str, verifier: str) -> dict:
    settings = get_settings()
    tenant = _tenant_segment(settings.entra_tenant)
    response = httpx.post(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data={
            "client_id": settings.entra_client_id,
            "client_secret": settings.entra_client_secret.get_secret_value(),
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.entra_redirect_uri,
            "code_verifier": verifier,
        },
        timeout=20,
    )
    if response.status_code != 200:
        raise RuntimeError("token exchange failed")
    return response.json()


def _read_profile(access_token: str) -> dict | None:
    if not access_token:
        return None
    response = httpx.get(
        "https://graph.microsoft.com/v1.0/me",
        params={"$select": "id,displayName,mail,userPrincipalName"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
        follow_redirects=False,
    )
    if response.status_code != 200:
        return None
    return response.json()


def _require_entra() -> None:
    settings = get_settings()
    if not settings.entra_client_id or not settings.entra_client_secret.get_secret_value():
        raise AppError(503, "Microsoft Entra ID is not configured")


def _tenant_segment(value: str) -> str:
    if value in {"common", "organizations", "consumers"}:
        return value
    try:
        UUID(value)
    except ValueError as exc:
        raise AppError(500, "ENTRA_TENANT is invalid") from exc
    return value


def _frontend(query: str) -> str:
    return f"{get_settings().frontend_url.rstrip('/')}/connections?{query}"


def _loads(raw: str) -> dict:
    import json

    value = json.loads(raw)
    if not isinstance(value, dict):
        raise AppError(500, "Stored Microsoft token is invalid")
    return value
