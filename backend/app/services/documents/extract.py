import hashlib
import logging
from io import BytesIO
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import Document
from app.services.documents.storage import LocalStorage

logger = logging.getLogger(__name__)

_MAX_EXTRACT_CHARS = 1_000_000
_ALLOWED = {
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def storage() -> LocalStorage:
    root = get_settings().storage_dir
    root.mkdir(parents=True, exist_ok=True)
    return LocalStorage(root)


def store_upload(session: Session, *, organization_id, user_id, filename: str, data: bytes) -> Document:
    safe_name = Path(filename).name
    extension = Path(safe_name).suffix.lower()
    if extension not in _ALLOWED:
        raise AppError(400, "Upload a PDF, DOCX, or TXT file")
    if len(data) > get_settings().max_upload_bytes:
        raise AppError(413, "File is too large")
    _validate_magic(extension, data)
    document = Document(
        organization_id=organization_id,
        uploaded_by=user_id,
        source="upload",
        filename=safe_name[:200],
        content_type=_ALLOWED[extension],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key="pending",
        status="stored",
    )
    session.add(document)
    session.flush()
    key = f"{organization_id}/{document.id}/original{extension}"
    storage().save(key, data)
    document.storage_key = key
    session.commit()
    from app.services.workflows.jobs import enqueue_document

    enqueue_document(document.id, organization_id)
    session.refresh(document)
    return document


def process_document(session: Session, document_id, organization_id) -> None:
    document = session.scalar(
        select(Document).where(Document.id == document_id, Document.organization_id == organization_id)
    )
    if document is None or document.status == "extracted":
        return
    try:
        data = storage().read(document.storage_key)
        extension = Path(document.filename).suffix.lower()
        text = _extract(extension, data)
    except Exception:
        logger.exception("Document extraction failed", extra={"document_id": str(document_id)})
        document.status = "failed"
        document.error_message = "The file could not be read"
        return
    if extension == ".pdf" and not text.strip():
        document.status = "needs_ocr"
        document.extracted_char_count = 0
        document.error_message = "No text was found. OCR is not enabled yet."
        return
    clipped = text[:_MAX_EXTRACT_CHARS]
    text_key = f"{organization_id}/{document.id}/text.txt"
    storage().save(text_key, clipped.encode("utf-8"))
    document.text_storage_key = text_key
    document.extracted_char_count = len(clipped)
    document.status = "extracted"
    document.error_message = None


def read_text(document: Document) -> str:
    if document.status == "needs_ocr":
        raise AppError(409, "This document needs OCR, which is not enabled yet")
    if not document.text_storage_key:
        raise AppError(409, "Text has not been extracted yet")
    return storage().read(document.text_storage_key).decode("utf-8")


def _validate_magic(extension: str, data: bytes) -> None:
    if extension == ".pdf" and not data.startswith(b"%PDF"):
        raise AppError(400, "The file is not a valid PDF")
    if extension == ".docx" and not data.startswith(b"PK"):
        raise AppError(400, "The file is not a valid DOCX")
    if extension == ".txt":
        if b"\x00" in data:
            raise AppError(400, "The text file is not valid UTF-8")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AppError(400, "The text file is not valid UTF-8") from exc


def _extract(extension: str, data: bytes) -> str:
    if extension == ".txt":
        return data.decode("utf-8")
    if extension == ".pdf":
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("encrypted pdf")
        return "\n".join((page.extract_text() or "") for page in reader.pages[:100])
    if extension == ".docx":
        document = DocxDocument(BytesIO(data))
        parts = [paragraph.text for paragraph in document.paragraphs]
        return "\n".join(parts)
    raise ValueError("unsupported")
