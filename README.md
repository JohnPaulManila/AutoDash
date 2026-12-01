# AutoDash

AutoDash is the backend for a multi-tenant AI automation service. Companies sign in, keep their data separate, store their own AI keys, connect Microsoft 365, and run workflows in the background.

This repository has a FastAPI backend and a React sign-in screen plus workspace dashboard.

## What you can run now

- Register, log in, and rotate refresh sessions.
- Organizations with roles: owner, administrator, workflow editor, approver, and read-only.
- Workflows with a trigger, conditions, an approval pause, and a log action.
- Manual runs, cron schedules, and signed webhooks.
- Execution history and a separate security audit log.
- Encrypted storage for AI keys and Microsoft OAuth tokens. Secret values are not returned after they are saved.
- PDF, DOCX, and TXT upload, with text extraction. Scanned PDFs stop at `needs_ocr`.
- Retries, idempotency keys, monthly run limits, and retention cleanup.

The engine is ready for the first real workflow: read an Outlook message, classify it, draft a reply, and wait for approval. The Microsoft and AI steps are described in the workflow templates, and enabling them is rejected until those connectors execute. OAuth connect itself is implemented.

## Local setup (Windows)

Install Python 3.11 or newer, Docker Desktop, and Git. The Docker image uses Python 3.12.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```

From the repository root, create `.env` from the example and replace the two secrets:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put the first value in `SECRET_KEY` and the second in `CREDENTIAL_ENCRYPTION_KEY`.

Start PostgreSQL and Redis:

```powershell
docker compose up -d postgres redis
```

The database role passwords in `docker-compose.yml` and `docker/postgres/init.sql` are for this local stack. Change them before any shared or production host.

Apply the schema and start the API from `backend` with the virtual environment active:

```powershell
alembic upgrade head
uvicorn app.main:app --reload
```

API docs: http://localhost:8000/docs

Health: http://localhost:8000/api/health

## Frontend

The React app is in `frontend`. It signs in against this API and opens the workspace dashboard.

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The dev server forwards `/api` to the API on port 8000, so the API has to be running first.

Readiness (database and Redis): http://localhost:8000/api/health/ready

Start the worker in a second terminal. On Windows, run it inside Docker or use the solo pool:

```powershell
docker compose up worker beat
```

```powershell
celery -A app.workers.celery_app:celery_app worker --loglevel=info --pool=solo
celery -A app.workers.celery_app:celery_app beat --loglevel=info
```

To run the API, worker, scheduler, database, and Redis together:

```powershell
docker compose up --build
```

## Try one workflow

Register a company:

```powershell
curl.exe -X POST http://localhost:8000/api/auth/register -H "Content-Type: application/json" -d "{\"email\":\"owner@example.com\",\"password\":\"correct-horse-battery\",\"full_name\":\"Ada Owner\",\"organization_name\":\"Northwind\"}"
```

Use the access token as `Authorization: Bearer ...`. Create the manual approval template, enable it, and start a run:

```powershell
curl.exe -X POST http://localhost:8000/api/workflows/from-template/manual-approval -H "Authorization: Bearer TOKEN"
curl.exe -X POST http://localhost:8000/api/workflows/WORKFLOW_ID/enable -H "Authorization: Bearer TOKEN"
curl.exe -X POST http://localhost:8000/api/workflows/WORKFLOW_ID/runs -H "Authorization: Bearer TOKEN" -H "Content-Type: application/json" -d "{\"payload\":{\"subject\":\"Invoice 18\"}}"
```

The run pauses at approval. An owner, administrator, or approver posts `{"decision":"approved"}` to `/api/approvals/{approval_id}`.

`GET /api/workflow-templates` also lists the Outlook draft workflow. It cannot be enabled yet.

## How a workflow runs

1. Trigger: manual, schedule, or webhook. Email is reserved for Microsoft Graph.
2. Condition: compare a field from the run payload.
3. Approval: pause until someone decides.
4. Action: record the outcome. AI and Graph actions plug in here later.
5. Log: each step stores status, attempts, and a short result. The audit log records who changed credentials, roles, and publications.

A step that already succeeded is not run again. Send an `idempotency_key` when starting a run so a retry does not create a second one. Transient step failures retry up to `max_attempts`.

## Tenant isolation

Every company record carries `organization_id`. The API checks membership and role before it reads or writes. On PostgreSQL, business tables also have row-level security. The API connects as `autodash_app`, which cannot see another company's rows. Migrations connect as the database owner. Do not point the API at the owner role; startup logs a warning if that role bypasses row-level security.

Users, organizations, memberships, refresh tokens, and short-lived OAuth state are outside row-level security so people can sign in and create a company. The application still checks membership for those routes.

## Microsoft 365

Set `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET`, `ENTRA_TENANT`, and `ENTRA_REDIRECT_URI` after you register an app in Microsoft Entra. The connect flow requests only `offline_access`, `User.Read`, and `Mail.Read`, and it uses PKCE. Some tenants must grant admin consent before a user can connect.

`GET /api/connections/microsoft/start` returns the authorize URL. The callback stores tokens encrypted and redirects to the frontend. Disconnect deletes the stored tokens. It does not remove the app from the customer's Entra tenant; that remains an administrator action in Microsoft.

Graph change notifications are not wired up yet. Subscriptions expire and need renewal, so the email trigger stays disabled until that lifecycle exists. The generic webhook endpoint is `POST /api/webhooks/{workflow_id}` with header `X-Webhook-Token`.

## Credentials and files

AI keys are encrypted with `CREDENTIAL_ENCRYPTION_KEY` before they are stored. The API returns a short hint, never the key. Custom provider URLs must be public HTTPS on port 443. Private, loopback, and link-local addresses are rejected.

Uploaded files go to private storage (`STORAGE_PATH`), not into PostgreSQL. Extracted text is a sidecar file.

## Operations

- `GET /api/health` answers even when dependencies are down. `GET /api/health/ready` checks PostgreSQL and Redis.
- Redis may keep a copy of the queue. PostgreSQL is the source of truth for runs. The scheduler requeues abandoned runs and marks a run failed after repeated interruptions.
- Retention settings on the organization control file deletion and how long step output is kept. Security audit events are not deleted automatically.
- `scripts/backup-postgres.ps1` writes a SQL dump to `backups/`. Run it on a schedule. Restore with `psql`.
- Plans are activated manually. `organizations.plan` and `organizations.status` are not editable from the API.

## Tests

```powershell
cd backend
pytest
```

## What is next

1. Register the Entra app and connect a test tenant.
2. Implement the Outlook steps: read a message, classify with the customer's AI key, draft a reply, wait for approval, and save the draft.
3. Extend the React dashboard with connections, approvals, and a workflow builder.
