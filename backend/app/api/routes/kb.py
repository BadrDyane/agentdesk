"""KB management endpoints."""
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.kb.ingest import IngestError, delete_document, ingest_document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/kb", tags=["kb"])


class KbDocumentOut(BaseModel):
    id: uuid.UUID
    source: str
    chunk_count: int
    content_hash: str

    class Config:
        from_attributes = True


@router.post("/documents", response_model=KbDocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: Annotated[UploadFile, File(...)],
    session: Annotated[Session, Depends(get_session)],
):
    """Upload a markdown or text file and ingest it into the KB."""
    if not file.filename:
        raise HTTPException(400, "Missing filename")

    raw = await file.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(400, "File is not valid UTF-8")

    try:
        document = await ingest_document(
            session=session,
            source=file.filename,
            text=text,
        )
    except IngestError as e:
        raise HTTPException(409, str(e))

    return document


@router.get("/documents", response_model=list[KbDocumentOut])
def list_documents(session: Annotated[Session, Depends(get_session)]):
    from app.db.models import KbDocument
    return session.query(KbDocument).order_by(KbDocument.created_at.desc()).all()


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_kb_document(
    document_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
):
    try:
        delete_document(session, document_id)
    except IngestError as e:
        raise HTTPException(404, str(e))