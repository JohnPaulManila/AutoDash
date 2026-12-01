from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, client_ip, require, require_active
from app.core.permissions import Permission
from app.db.session import get_db
from app.db.tenant import get_for_org
from app.models import Approval, StepRun, Workflow, WorkflowRun, WorkflowVersion
from app.schemas.api import (
    DecisionWrite,
    EnableResponse,
    RunCreate,
    RunDetail,
    RunOut,
    StepRunOut,
    ApprovalOut,
    WorkflowOut,
    WorkflowUpdate,
    WorkflowWrite,
)
from app.services.workflows.service import (
    create_from_template,
    create_workflow,
    decide_approval,
    disable_workflow,
    enable_workflow,
    rotate_webhook_secret,
    start_run,
    update_workflow,
)
from app.services.workflows.templates import TEMPLATES

router = APIRouter()


def _workflow_out(db: Session, workflow: Workflow) -> WorkflowOut:
    version_number = None
    published = None
    if workflow.current_version_id is not None:
        published = db.scalar(
            select(WorkflowVersion).where(
                WorkflowVersion.id == workflow.current_version_id,
                WorkflowVersion.organization_id == workflow.organization_id,
            )
        )
        if published is not None:
            version_number = published.version_number
    changed = published is None or published.definition != workflow.draft_definition
    return WorkflowOut(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        status=workflow.status,
        draft_definition=workflow.draft_definition,
        current_version=version_number,
        has_unpublished_changes=changed,
        webhook_hint=workflow.webhook_secret_hint,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
    )


@router.get("/workflow-templates")
def list_templates(_ctx: Annotated[TenantContext, Depends(require(Permission.workflows_read))]):
    return [
        {"key": item["key"], "name": item["name"], "ready": item["ready"], "summary": item["summary"], "definition": item["definition"]}
        for item in TEMPLATES.values()
    ]


@router.post("/workflows/from-template/{template_key}", response_model=WorkflowOut)
def from_template(
    template_key: str,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_write))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = create_from_template(
        db, organization=ctx.organization, user=ctx.user, template_key=template_key, ip=client_ip(request)
    )
    db.flush()
    return _workflow_out(db, workflow)


@router.post("/workflows", response_model=WorkflowOut)
def create(
    body: WorkflowWrite,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_write))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = create_workflow(
        db,
        organization=ctx.organization,
        user=ctx.user,
        name=body.name,
        description=body.description,
        definition=body.definition,
        ip=client_ip(request),
    )
    db.flush()
    return _workflow_out(db, workflow)


@router.get("/workflows")
def list_workflows(
    ctx: Annotated[TenantContext, Depends(require(Permission.workflows_read))],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    filters = (Workflow.organization_id == ctx.organization.id,)
    total = db.scalar(select(func.count()).select_from(Workflow).where(*filters))
    rows = db.scalars(
        select(Workflow).where(*filters).order_by(Workflow.updated_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [_workflow_out(db, row) for row in rows], "total": total or 0}


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
def get_workflow(
    workflow_id: UUID,
    ctx: Annotated[TenantContext, Depends(require(Permission.workflows_read))],
    db: Annotated[Session, Depends(get_db)],
):
    return _workflow_out(db, get_for_org(db, Workflow, ctx.organization.id, workflow_id))


@router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
def patch_workflow(
    workflow_id: UUID,
    body: WorkflowUpdate,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_write))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = get_for_org(db, Workflow, ctx.organization.id, workflow_id)
    update_workflow(db, workflow, name=body.name, description=body.description, definition=body.definition)
    return _workflow_out(db, workflow)


@router.post("/workflows/{workflow_id}/enable", response_model=EnableResponse)
def enable(
    workflow_id: UUID,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_write))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = get_for_org(db, Workflow, ctx.organization.id, workflow_id)
    secret = enable_workflow(db, workflow, user=ctx.user, ip=client_ip(request))
    version = db.scalar(
        select(WorkflowVersion.version_number).where(WorkflowVersion.id == workflow.current_version_id)
    )
    return EnableResponse(
        status=workflow.status,
        current_version=version or 1,
        webhook_secret=secret,
        webhook_hint=workflow.webhook_secret_hint,
    )


@router.post("/workflows/{workflow_id}/disable", response_model=WorkflowOut)
def disable(
    workflow_id: UUID,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_write))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = get_for_org(db, Workflow, ctx.organization.id, workflow_id)
    disable_workflow(db, workflow, user=ctx.user, ip=client_ip(request))
    return _workflow_out(db, workflow)


@router.post("/workflows/{workflow_id}/webhook-secret")
def rotate_secret(
    workflow_id: UUID,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_write))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = get_for_org(db, Workflow, ctx.organization.id, workflow_id)
    secret = rotate_webhook_secret(db, workflow)
    return {"webhook_secret": secret, "webhook_hint": workflow.webhook_secret_hint}


@router.post("/workflows/{workflow_id}/runs", response_model=RunOut)
def run_workflow(
    workflow_id: UUID,
    body: RunCreate,
    request: Request,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.workflows_run))],
    db: Annotated[Session, Depends(get_db)],
):
    workflow = get_for_org(db, Workflow, ctx.organization.id, workflow_id)
    run = start_run(
        db,
        organization=ctx.organization,
        workflow=workflow,
        user_id=ctx.user.id,
        trigger_type="manual",
        payload=body.payload,
        idempotency_key=body.idempotency_key,
        ip=client_ip(request),
    )
    db.refresh(run)
    return run


@router.get("/runs")
def list_runs(
    ctx: Annotated[TenantContext, Depends(require(Permission.runs_read))],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    filters = (WorkflowRun.organization_id == ctx.organization.id,)
    total = db.scalar(select(func.count()).select_from(WorkflowRun).where(*filters))
    rows = db.scalars(
        select(WorkflowRun).where(*filters).order_by(WorkflowRun.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [RunOut.model_validate(row) for row in rows], "total": total or 0}


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(
    run_id: UUID,
    ctx: Annotated[TenantContext, Depends(require(Permission.runs_read))],
    db: Annotated[Session, Depends(get_db)],
):
    run = get_for_org(db, WorkflowRun, ctx.organization.id, run_id)
    steps = db.scalars(select(StepRun).where(StepRun.workflow_run_id == run.id).order_by(StepRun.created_at)).all()
    approvals = db.scalars(select(Approval).where(Approval.workflow_run_id == run.id)).all()
    payload = RunOut.model_validate(run).model_dump(mode="json")
    payload["steps"] = [StepRunOut.model_validate(step).model_dump(mode="json") for step in steps]
    payload["approvals"] = [ApprovalOut.model_validate(item).model_dump(mode="json") for item in approvals]
    return payload


@router.post("/approvals/{approval_id}", response_model=RunOut)
def decide(
    approval_id: UUID,
    body: DecisionWrite,
    ctx: Annotated[TenantContext, Depends(require_active(Permission.approvals_decide))],
    db: Annotated[Session, Depends(get_db)],
):
    if body.decision not in {"approved", "rejected"}:
        from app.core.errors import AppError

        raise AppError(400, "Decision must be approved or rejected")
    approval = get_for_org(db, Approval, ctx.organization.id, approval_id)
    run = get_for_org(db, WorkflowRun, ctx.organization.id, approval.workflow_run_id)
    decide_approval(db, approval=approval, run=run, user=ctx.user, decision=body.decision, note=body.note)
    db.refresh(run)
    return run
