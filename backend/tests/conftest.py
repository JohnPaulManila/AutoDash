import os
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

_ROOT = Path(tempfile.mkdtemp(prefix="autodash-"))
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-0123456789abcdef-extra"
os.environ["CREDENTIAL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///" + (_ROOT / "test.db").as_posix()
os.environ["MIGRATION_DATABASE_URL"] = ""
os.environ["STORAGE_PATH"] = str(_ROOT / "storage")
os.environ["TASK_EAGER"] = "true"
os.environ["REDIS_URL"] = "redis://localhost:6379/15"
os.environ.pop("MIGRATION_DATABASE_URL", None)

import app.models  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    application = create_app()
    with TestClient(application) as test_client:
        yield test_client
    engine.dispose()


def register(client, email="owner@example.com", organization="Northwind", name="Ada Owner"):
    response = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "correct-horse-battery",
            "full_name": name,
            "organization_name": organization,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
