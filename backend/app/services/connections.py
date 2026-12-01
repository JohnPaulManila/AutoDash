import json

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import decrypt_secret, encrypt_secret, secret_hint
from app.core.errors import AppError
from app.core.network import assert_public_https
from app.models import Connection, EncryptedCredential
from app.services.audit import record_audit

_PROVIDER_ROOTS = {
    "openai": "https://api.openai.com",
    "anthropic": "https://api.anthropic.com",
}
_AI_PROVIDERS = set(_PROVIDER_ROOTS) | {"azure_openai"}


def create_ai_connection(
    session: Session,
    *,
    organization,
    user,
    provider: str,
    display_name: str,
    api_key: str,
    base_url: str | None,
    ip: str | None,
) -> Connection:
    if provider not in _AI_PROVIDERS:
        raise AppError(400, "Unsupported AI provider")
    cleaned = api_key.strip()
    if not cleaned or len(cleaned) > 512 or any(char in cleaned for char in "\r\n"):
        raise AppError(400, "API key is invalid")
    if provider == "azure_openai":
        if not base_url:
            raise AppError(400, "Azure OpenAI needs the resource URL")
        root = base_url.strip().rstrip("/")
    else:
        root = (base_url or _PROVIDER_ROOTS[provider]).rstrip("/")
    _probe(provider, cleaned, root)
    connection = Connection(
        organization_id=organization.id,
        provider=provider,
        display_name=display_name.strip(),
        status="connected",
        details={"base_url": root},
        scopes=[],
        created_by=user.id,
    )
    session.add(connection)
    session.flush()
    ciphertext, version = encrypt_secret(cleaned)
    session.add(
        EncryptedCredential(
            organization_id=organization.id,
            connection_id=connection.id,
            kind="api_key",
            ciphertext=ciphertext,
            hint=secret_hint(cleaned),
            key_version=version,
        )
    )
    record_audit(
        session,
        organization_id=organization.id,
        actor_user_id=user.id,
        action="credential.created",
        resource_type="connection",
        resource_id=str(connection.id),
        details={"provider": provider},
        ip_address=ip,
    )
    return connection


def disconnect(session: Session, connection: Connection, *, user, ip: str | None) -> None:
    credentials = session.scalars(
        select(EncryptedCredential).where(EncryptedCredential.connection_id == connection.id)
    ).all()
    for credential in credentials:
        session.delete(credential)
    connection.status = "disconnected"
    record_audit(
        session,
        organization_id=connection.organization_id,
        actor_user_id=user.id,
        action="connection.disconnected",
        resource_type="connection",
        resource_id=str(connection.id),
        details={"provider": connection.provider},
        ip_address=ip,
    )


def load_secret(session: Session, connection: Connection) -> str:
    credential = session.scalar(
        select(EncryptedCredential).where(
            EncryptedCredential.connection_id == connection.id,
            EncryptedCredential.organization_id == connection.organization_id,
        )
    )
    if credential is None:
        raise AppError(404, "No credential is stored for this connection")
    return decrypt_secret(credential.ciphertext, credential.key_version)


def _models_url(provider: str, root: str) -> str:
    if root != _PROVIDER_ROOTS[provider] and not root.startswith("https://"):
        raise AppError(400, "Only public HTTPS URLs are allowed")
    return assert_public_https(f"{root}/v1/models")


def ask_provider(session: Session, connection: Connection, prompt: str) -> str:
    if connection.provider not in {"openai", "anthropic"} or connection.status != "connected":
        raise AppError(400, "Choose a connected OpenAI or Claude key")
    text = prompt.strip()
    if not text or len(text) > 1000:
        raise AppError(400, "Enter a prompt of 1 to 1000 characters")
    secret = load_secret(session, connection)
    root = str((connection.details or {}).get("base_url") or _PROVIDER_ROOTS[connection.provider]).rstrip("/")
    system = (
        "You are answering through the customer's own AI account. "
        "You cannot see their Microsoft 365, mail, files, spreadsheets, or employee records. "
        "If they ask for a person's data or a company file, say that those records are not available."
    )
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            if connection.provider == "anthropic":
                response = client.post(
                    assert_public_https(f"{root}/v1/messages"),
                    headers={
                        "anthropic-version": "2023-06-01",
                        "x-api-key": secret,
                        "content-type": "application/json",
                    },
                    json={
                        "model": "claude-3-5-haiku-latest",
                        "max_tokens": 400,
                        "system": system,
                        "messages": [{"role": "user", "content": text}],
                    },
                )
            else:
                response = client.post(
                    assert_public_https(f"{root}/v1/chat/completions"),
                    headers={"Authorization": f"Bearer {secret}", "content-type": "application/json"},
                    json={
                        "model": "gpt-4o-mini",
                        "max_tokens": 400,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": text},
                        ],
                    },
                )
    except httpx.HTTPError as exc:
        raise AppError(400, "The AI provider could not be reached") from exc
    if response.status_code < 200 or response.status_code >= 300:
        raise AppError(400, f"The provider rejected the prompt (HTTP {response.status_code})")
    return _reply_text(connection.provider, response.json())[:4000]


def _reply_text(provider: str, body: dict) -> str:
    if provider == "anthropic":
        parts = body.get("content")
        if isinstance(parts, list):
            text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
            if text.strip():
                return text.strip()
    choices = body.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str) and content.strip():
            return content.strip()
    raise AppError(502, "The provider returned an empty reply")


def _probe(provider: str, api_key: str, root: str) -> None:
    if provider == "azure_openai":
        url = assert_public_https(f"{root}/openai/models?api-version=2024-10-21")
        headers = {"api-key": api_key}
    else:
        url = _models_url(provider, root)
        headers = (
            {"anthropic-version": "2023-06-01", "x-api-key": api_key}
            if provider == "anthropic"
            else {"Authorization": f"Bearer {api_key}"}
        )
    try:
        with httpx.Client(timeout=20, follow_redirects=False) as client:
            response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise AppError(400, "The AI provider could not be reached") from exc
    if response.status_code < 200 or response.status_code >= 300:
        raise AppError(400, f"The provider rejected the key (HTTP {response.status_code})")


def store_oauth_bundle(session: Session, connection: Connection, bundle: dict) -> None:
    encoded = json.dumps(bundle)
    ciphertext, version = encrypt_secret(encoded)
    existing = session.scalar(
        select(EncryptedCredential).where(
            EncryptedCredential.connection_id == connection.id,
            EncryptedCredential.kind == "oauth_token",
        )
    )
    hint = "oauth token"
    if existing is None:
        session.add(
            EncryptedCredential(
                organization_id=connection.organization_id,
                connection_id=connection.id,
                kind="oauth_token",
                ciphertext=ciphertext,
                hint=hint,
                key_version=version,
            )
        )
        return
    existing.ciphertext = ciphertext
    existing.key_version = version
    existing.hint = hint
