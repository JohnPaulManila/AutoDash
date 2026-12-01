from datetime import UTC, datetime
from uuid import UUID

from app.core.encryption import decrypt_secret, encrypt_secret
from app.core.errors import AppError, TransientError
from app.core.network import assert_public_https
from app.core.permissions import MemberRole, Permission, has_permission
from app.db.session import SessionLocal
from app.models import Organization, User, Workflow, WorkflowRun, WorkflowVersion
from app.services.workflows.engine import execute_run
from app.services.workflows.handlers import StepResult
from tests.conftest import auth_header, register


def test_permissions_and_secrets():
    assert has_permission(MemberRole.owner, Permission.credentials_manage)
    assert has_permission(MemberRole.approver, Permission.approvals_decide)
    assert not has_permission(MemberRole.workflow_editor, Permission.credentials_manage)
    assert not has_permission(MemberRole.read_only, Permission.workflows_write)
    ciphertext, version = encrypt_secret("sk-live-secret-value")
    assert decrypt_secret(ciphertext, version) == "sk-live-secret-value"
    assert "sk-live" not in ciphertext
    for blocked in ("http://example.com/v1", "https://127.0.0.1/v1", "https://10.1.1.5/v1", "https://localhost/v1"):
        try:
            assert_public_https(blocked)
        except AppError as exc:
            assert exc.status_code == 400
        else:
            raise AssertionError(blocked)


def test_step_retry_does_not_repeat_success(client):
    owner = register(client)
    calls = {"count": 0}

    def flaky(_ctx):
        calls["count"] += 1
        if calls["count"] == 1:
            raise TransientError("temporary")
        return StepResult({"message": "done"})

    session = SessionLocal()
    user = session.get(User, UUID(owner["user"]["id"]))
    organization = session.get(Organization, UUID(owner["organization"]["id"]))
    workflow = Workflow(
        organization_id=organization.id,
        name="Retry",
        status="enabled",
        owner_user_id=user.id,
        draft_definition={},
    )
    session.add(workflow)
    session.flush()
    version = WorkflowVersion(
        organization_id=organization.id,
        workflow_id=workflow.id,
        version_number=1,
        definition={
            "trigger": {"type": "manual", "config": {}},
            "steps": [
                {
                    "key": "record",
                    "type": "action",
                    "action": "log.record",
                    "config": {"message": "x"},
                    "timeout_seconds": 30,
                    "on_failure": "retry",
                    "max_attempts": 3,
                }
            ],
        },
        published_at=datetime.now(UTC),
    )
    session.add(version)
    session.flush()
    run = WorkflowRun(
        organization_id=organization.id,
        workflow_id=workflow.id,
        workflow_version_id=version.id,
        status="queued",
        trigger_type="manual",
        trigger_event={},
        context={},
    )
    session.add(run)
    session.commit()
    execute_run(session, run.id, organization.id, handlers={"log.record": flaky})
    session.refresh(run)
    assert run.status == "succeeded"
    assert calls["count"] == 2
    execute_run(session, run.id, organization.id, handlers={"log.record": flaky})
    assert calls["count"] == 2
    session.close()


def test_run_limit(client):
    owner = register(client)
    headers = auth_header(owner["access_token"])
    created = client.post(
        "/api/workflows/from-template/manual-log",
        headers=headers,
    )
    workflow_id = created.json()["id"]
    assert client.post(f"/api/workflows/{workflow_id}/enable", headers=headers).status_code == 200
    from app.db.session import SessionLocal
    from app.models import Organization

    session = SessionLocal()
    organization = session.get(Organization, UUID(owner["organization"]["id"]))
    organization.monthly_run_limit = 1
    session.commit()
    session.close()
    first = client.post(f"/api/workflows/{workflow_id}/runs", headers=headers, json={"payload": {"subject": "invoice", "sender": "a@b.com"}})
    assert first.status_code == 200, first.text
    second = client.post(f"/api/workflows/{workflow_id}/runs", headers=headers, json={"payload": {"subject": "invoice"}})
    assert second.status_code == 429
