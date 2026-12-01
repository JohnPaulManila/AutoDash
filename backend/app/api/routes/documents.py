from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext, require, require_active
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import Permission
from app.db.session import get_db
from app.db.tenant import get_for_org
from app.models import Document
from app.schemas.api import DocumentOut
from app.services.audit import record_audit
from app.services.documents.extract import read_text, storage, store_upload

router = APIRouter(prefix="/documents")


@router.post("", response_model=DocumentOut)
def upload_document(
    ctx: Annotated[TenantContext, Depends(require_active(Permission.documents_write))],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    limit = get_settings().max_upload_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "File is too large")
    document = store_upload(
        db,
        organization_id=ctx.organization.id,
        user_id=ctx.user.id,
        filename=file.filename or "upload.txt",
        data=data,
    )
    record_audit(
        db,
        organization_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        action="document.uploaded",
        resource_type="document",
        resource_id=str(document.id),
        details={"filename": document.filename, "status": document.status},
    )
    return document


@router.get("")
def list_documents(
    ctx: Annotated[TenantContext, Depends(require(Permission.documents_read))],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    filters = (Document.organization_id == ctx.organization.id,)
    total = db.scalar(select(func.count()).select_from(Document).where(*filters))
    rows = db.scalars(
        select(Document).where(*filters).order_by(Document.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [DocumentOut.model_validate(row) for row in rows], "total": total or 0}


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: UUID,
    ctx: Annotated[TenantContext, Depends(require(Permission.documents_read))],
    db: Annotated[Session, Depends(get_db)],
):
    return get_for_org(db, Document, ctx.organization.id, document_id)


@router.get("/{document_id}/text")
def document_text(
    document_id: UUID,
    ctx: Annotated[TenantContext, Depends(require(Permission.documents_read))],
    db: Annotated[Session, Depends(get_db)],
):
    document = get_for_org(db, Document, ctx.organization.id, document_id)
    return {"text": read_text(document)}


@router.get("/{document_id}/file")
def document_file(
    document_id: UUID,
    ctx: Annotated[TenantContext, Depends(require(Permission.documents_read))],
    db: Annotated[Session, Depends(get_db)],
):
    document = get_for_org(db, Document, ctx.organization.id, document_id)
    path = storage().path_for(document.storage_key)
    return FileResponse(path, filename=document.filename, media_type=document.content_type)
