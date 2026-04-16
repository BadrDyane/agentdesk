"""
KB document ingestion pipeline.
Flow: text -> chunks -> embed each chunk -> insert to Postgres + Chroma in lockstep.
"""
import hashlib
import logging
import uuid

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import KbChunk, KbDocument
from app.kb.chroma_client import get_kb_collection
from app.kb.chunker import chunk_text
from app.llm.client import LLMClient

logger = logging.getLogger(__name__)


class IngestError(Exception):
    pass


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def ingest_document(
    session: Session,
    source: str,
    text: str,
    extra_metadata: dict | None = None,
) -> KbDocument:
    """
    Ingest a document end-to-end:
      1. Hash content; if already ingested, raise.
      2. Chunk text.
      3. Embed all chunks (one batched OpenAI call).
      4. Insert KbDocument + KbChunks to Postgres (transaction).
      5. Insert vectors to Chroma using the same chunk UUIDs.

    If Chroma insert fails, we roll back the Postgres transaction so we don't
    end up with orphaned rows. Postgres is the system of record; Chroma mirrors it.
    """
    if not text.strip():
        raise IngestError("Document is empty")

    content_hash = _content_hash(text)

    # Idempotency: same content = no re-ingest
    existing = session.query(KbDocument).filter_by(content_hash=content_hash).first()
    if existing is not None:
        raise IngestError(f"Document already ingested (id={existing.id})")

    chunks = chunk_text(text)
    if not chunks:
        raise IngestError("Chunker produced no chunks")

    logger.info(
        "Ingesting document",
        extra={"source": source, "n_chunks": len(chunks)},
    )

    # Embed all chunks in one API call (batched)
    llm = LLMClient()
    embed_response = await llm.embed(
        model=settings.model_embedding,
        texts=[c.text for c in chunks],
    )
    if len(embed_response.vectors) != len(chunks):
        raise IngestError(
            f"Embedding count mismatch: got {len(embed_response.vectors)}, expected {len(chunks)}"
        )

    # Pre-generate UUIDs so we can use the same IDs in Postgres and Chroma
    chunk_ids = [uuid.uuid4() for _ in chunks]

    # Postgres insert (transactional)
    document = KbDocument(
        source=source,
        content_hash=content_hash,
        chunk_count=len(chunks),
        extra_metadata=extra_metadata or {},
    )
    session.add(document)
    session.flush()  # populate document.id

    for chunk, chunk_id in zip(chunks, chunk_ids):
        kb_chunk = KbChunk(
            id=chunk_id,
            document_id=document.id,
            chunk_index=chunk.index,
            text=chunk.text,
            token_count=chunk.token_count,
        )
        session.add(kb_chunk)

    # Chroma insert. If this fails, we rollback Postgres before re-raising.
    try:
        collection = get_kb_collection()
        collection.add(
            ids=[str(cid) for cid in chunk_ids],
            embeddings=embed_response.vectors,
            documents=[c.text for c in chunks],
            metadatas=[
                {
                    "document_id": str(document.id),
                    "chunk_index": c.index,
                    "source": source,
                }
                for c in chunks
            ],
        )
    except Exception as e:
        session.rollback()
        logger.error("Chroma insert failed; Postgres rolled back", extra={"err": str(e)})
        raise IngestError(f"Chroma insert failed: {e}") from e

    session.commit()
    logger.info(
        "Document ingested",
        extra={
            "document_id": str(document.id),
            "source": source,
            "n_chunks": len(chunks),
            "embed_cost_usd": str(embed_response.cost_usd),
        },
    )
    return document


def delete_document(session: Session, document_id: uuid.UUID) -> None:
    """Delete document + its chunks from Postgres and Chroma."""
    document = session.get(KbDocument, document_id)
    if document is None:
        raise IngestError(f"Document not found: {document_id}")

    # Get chunk IDs before deletion for Chroma cleanup
    chunk_ids = [str(c.id) for c in document.chunks]

    # Delete from Chroma first; if it fails, Postgres still has truth
    if chunk_ids:
        try:
            collection = get_kb_collection()
            collection.delete(ids=chunk_ids)
        except Exception as e:
            logger.error("Chroma delete failed", extra={"err": str(e)})
            raise IngestError(f"Chroma delete failed: {e}") from e

    session.delete(document)  # cascade deletes chunks
    session.commit()
    logger.info(
        "Document deleted",
        extra={"document_id": str(document_id), "n_chunks": len(chunk_ids)},
    )