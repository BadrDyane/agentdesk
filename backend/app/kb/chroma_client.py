"""
ChromaDB HTTP client wrapper.
Uses the official chromadb Python client, which handles Windows networking
correctly (unlike raw httpx, which had issues with wslrelay on IPv6 localhost).
"""
import logging
from functools import lru_cache

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaSettings

from app.config import settings

logger = logging.getLogger(__name__)

KB_COLLECTION_NAME = "kb_chunks"


@lru_cache(maxsize=1)
def get_chroma_client() -> ClientAPI:
    """Return a singleton ChromaDB HTTP client."""
    client = chromadb.HttpClient(
        host=settings.chroma_host,
        port=settings.chroma_port,
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    # Probe at construction time so failures surface immediately
    client.heartbeat()
    logger.info("Chroma client connected", extra={
        "host": settings.chroma_host,
        "port": settings.chroma_port,
    })
    return client


def get_kb_collection() -> Collection:
    """Get or create the KB chunks collection."""
    client = get_chroma_client()
    # We pass embedding_function=None because we generate embeddings ourselves
    # via OpenAI (text-embedding-3-small) and pass them in directly. This keeps
    # us in control of the embedding model and lets us track cost.
    return client.get_or_create_collection(
        name=KB_COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )