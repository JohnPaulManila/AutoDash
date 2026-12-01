from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import AppError

_KEY_VERSION = "1"


def encrypt_secret(value: str) -> tuple[str, str]:
    key = get_settings().credential_encryption_key.get_secret_value().encode("utf-8")
    token = Fernet(key).encrypt(value.encode("utf-8")).decode("ascii")
    return token, _KEY_VERSION


def decrypt_secret(ciphertext: str, key_version: str) -> str:
    if key_version != _KEY_VERSION:
        raise AppError(500, "Stored credential uses an unknown encryption key version")
    key = get_settings().credential_encryption_key.get_secret_value().encode("utf-8")
    try:
        return Fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise AppError(500, "Stored credential could not be decrypted") from exc


def secret_hint(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) < 8:
        return "saved"
    return f"{cleaned[:2]}…{cleaned[-4:]}"
