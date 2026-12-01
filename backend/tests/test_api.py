from io import BytesIO

from docx import Document as DocxDocument
from pypdf import PdfWriter

from tests.conftest import auth_header, register

LOG_DEFINITION = {
    "trigger": {"type": "manual", "config": {}},
    "steps": [
        {
            "key": "record",
            "type": "action",
            "action": "log.record",
            "config": {"message": "Hello {{name}}"},
            "timeout_seconds": 30,
            "on_failure": "fail",
            "max_attempts": 1,
        }
    ],
}


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_register_login_and_tenant_isolation(client):
    owner = register(client)
    other = register(client, email="other@example.com", organization="Contoso", name="Grace Other")
    headers = auth_header(owner["access_token"])
    created = client.post(
        "/api/workflows",
        headers=headers,
        json={"name": "Inbox", "description": "First", "definition": LOG_DEFINITION},
    )
    assert created.status_code == 200, created.text
    workflow_id = created.json()["id"]

    denied = client.get(f"/api/workflows/{workflow_id}", headers=auth_header(other["access_token"]))
    assert denied.status_code == 404

    wrong_org = client.get(
        f"/api/workflows/{workflow_id}",
        headers={**auth_header(other["access_token"]), "X-Organization-Id": owner["organization"]["id"]},
    )
    assert wrong_org.status_code == 403

    login = client.post("/api/auth/login", json={"email": "owner@example.com", "password": "wrong-password-1"})
    assert login.status_code == 401
    bad_refresh = client.post("/api/auth/refresh", json={"refresh_token": owner["refresh_token"] + "nope"})
    assert bad_refresh.status_code == 401


def test_workflow_run_approval_webhook_and_roles(client):
    owner = register(client)
    headers = auth_header(owner["access_token"])
    created = client.post("/api/workflows/from-template/manual-approval", headers=headers)
    assert created.status_code == 200, created.text
    workflow_id = created.json()["id"]
    enabled = client.post(f"/api/workflows/{workflow_id}/enable", headers=headers)
    assert enabled.status_code == 200, enabled.text

    blocked = client.post(
        "/api/workflows",
        headers=headers,
        json={
            "name": "Future mail",
            "definition": {
                "trigger": {"type": "email", "config": {}},
                "steps": [
                    {
                        "key": "record",
                        "type": "action",
                        "action": "log.record",
                        "config": {"message": "x"},
                        "timeout_seconds": 30,
                        "on_failure": "fail",
                        "max_attempts": 1,
                    }
                ],
            },
        },
    )
    draft_id = blocked.json()["id"]
    cannot_enable = client.post(f"/api/workflows/{draft_id}/enable", headers=headers)
    assert cannot_enable.status_code == 400

    running = client.post(
        f"/api/workflows/{workflow_id}/runs",
        headers=headers,
        json={"payload": {"subject": "Invoice 18"}, "idempotency_key": "run-1"},
    )
    assert running.status_code == 200, running.text
    assert running.json()["status"] == "waiting_approval"
    again = client.post(
        f"/api/workflows/{workflow_id}/runs",
        headers=headers,
        json={"payload": {"subject": "Invoice 18"}, "idempotency_key": "run-1"},
    )
    assert again.json()["id"] == running.json()["id"]

    detail = client.get(f"/api/runs/{running.json()['id']}", headers=headers)
    approval_id = detail.json()["approvals"][0]["id"]
    decision = client.post(
        f"/api/approvals/{approval_id}",
        headers=headers,
        json={"decision": "approved", "note": "Looks right"},
    )
    assert decision.status_code == 200, decision.text
    finished = client.get(f"/api/runs/{running.json()['id']}", headers=headers)
    assert finished.json()["status"] == "succeeded"
    assert finished.json()["steps"][-1]["output"]["message"] == "Approved: Invoice 18"

    reader = register(client, email="reader@example.com", organization="Reader Co", name="Riley Reader")
    added = client.post(
        "/api/organizations/members",
        headers=headers,
        json={"email": "reader@example.com", "role": "read_only"},
    )
    assert added.status_code == 200, added.text
    reader_headers = {
        **auth_header(reader["access_token"]),
        "X-Organization-Id": owner["organization"]["id"],
    }
    forbidden = client.post(
        "/api/workflows",
        headers=reader_headers,
        json={"name": "Nope", "definition": LOG_DEFINITION},
    )
    assert forbidden.status_code == 403

    audit = client.get("/api/audit-events", headers=headers)
    assert audit.status_code == 200
    assert any(item["action"] == "workflow.enabled" for item in audit.json()["items"])
    hidden_audit = client.get("/api/audit-events", headers=reader_headers)
    assert hidden_audit.status_code == 403


def test_webhook_and_schedule(client):
    owner = register(client)
    headers = auth_header(owner["access_token"])
    definition = {
        "trigger": {"type": "webhook", "config": {}},
        "steps": LOG_DEFINITION["steps"],
    }
    created = client.post(
        "/api/workflows",
        headers=headers,
        json={"name": "Hook", "definition": definition},
    )
    workflow_id = created.json()["id"]
    enabled = client.post(f"/api/workflows/{workflow_id}/enable", headers=headers)
    secret = enabled.json()["webhook_secret"]
    assert secret
    missing = client.post(f"/api/webhooks/{workflow_id}", json={"name": "Ada"})
    assert missing.status_code == 401
    accepted = client.post(
        f"/api/webhooks/{workflow_id}",
        headers={"X-Webhook-Token": secret},
        json={"name": "Ada"},
    )
    assert accepted.status_code == 200, accepted.text
    listed = client.get("/api/runs", headers=headers)
    assert listed.json()["total"] == 1
    run_id = accepted.json()["run_id"]
    detail = client.get(f"/api/runs/{run_id}", headers=headers)
    assert detail.json()["status"] == "succeeded"
    assert detail.json()["steps"][0]["output"]["message"] == "Hello Ada"

    scheduled = client.post(
        "/api/workflows",
        headers=headers,
        json={
            "name": "Morning",
            "definition": {
                "trigger": {"type": "schedule", "config": {"cron": "0 9 * * *", "timezone": "UTC"}},
                "steps": LOG_DEFINITION["steps"],
            },
        },
    )
    schedule_id = scheduled.json()["id"]
    assert client.post(f"/api/workflows/{schedule_id}/enable", headers=headers).status_code == 200
    from datetime import UTC, datetime, timedelta
    from uuid import UUID

    from sqlalchemy import select

    from app.db.session import SessionLocal
    from app.models import ScheduledJob
    from app.services.workflows.scheduler import dispatch_due_schedules

    session = SessionLocal()
    job = session.scalar(select(ScheduledJob).where(ScheduledJob.workflow_id == UUID(schedule_id)))
    job.next_run_at = datetime.now(UTC) - timedelta(minutes=5)
    session.commit()
    session.close()
    assert dispatch_due_schedules() == 1


def test_documents_and_retention(client):
    owner = register(client)
    headers = auth_header(owner["access_token"])
    uploaded = client.post(
        "/api/documents",
        headers=headers,
        files={"file": ("note.txt", b"Invoice total 42", "text/plain")},
    )
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["status"] == "extracted"
    assert "ciphertext" not in uploaded.text
    text = client.get(f"/api/documents/{body['id']}/text", headers=headers)
    assert text.json()["text"] == "Invoice total 42"

    buffer = BytesIO()
    document = DocxDocument()
    document.add_paragraph("Quarterly invoice")
    document.save(buffer)
    docx = client.post(
        "/api/documents",
        headers=headers,
        files={"file": ("note.docx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert docx.status_code == 200, docx.text
    assert "Quarterly invoice" in client.get(f"/api/documents/{docx.json()['id']}/text", headers=headers).json()["text"]

    pdf_buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(pdf_buffer)
    pdf = client.post(
        "/api/documents",
        headers=headers,
        files={"file": ("scan.pdf", pdf_buffer.getvalue(), "application/pdf")},
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.json()["status"] == "needs_ocr"

    rejected = client.post("/api/documents", headers=headers, files={"file": ("app.exe", b"MZ", "application/octet-stream")})
    assert rejected.status_code == 400

    from datetime import UTC, datetime, timedelta
    from uuid import UUID

    from app.db.session import SessionLocal
    from app.models import Document, Organization
    from app.services.maintenance import apply_retention

    session = SessionLocal()
    organization = session.get(Organization, UUID(owner["organization"]["id"]))
    organization.files_retention_days = 1
    stored = session.get(Document, UUID(body["id"]))
    stored.created_at = datetime.now(UTC) - timedelta(days=3)
    apply_retention(session, organization)
    session.commit()
    assert session.get(Document, UUID(body["id"])) is None
    session.close()
