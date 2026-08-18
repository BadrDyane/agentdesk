"""
KB search tool.
Returns top-k semantically similar chunks for a given query.
"""
import logging
from dataclasses import dataclass
from decimal import Decimal

from app.config import settings
from app.kb.chroma_client import get_kb_collection
from app.llm.client import LLMClient

logger = logging.getLogger(__name__)


@dataclass
class KbSearchHit:
    chunk_id: str
    document_id: str
    source: str
    chunk_index: int
    text: str
    similarity: float  # 1.0 = identical, 0.0 = orthogonal, -1.0 = opposite


@dataclass
class KbSearchResult:
    hits: list[KbSearchHit]
    embed_cost_usd: Decimal
    latency_ms: int


class KbSearchError(RuntimeError):
    """Retrieval failed after an embedding cost may already have been incurred."""

    def __init__(self, message: str, embed_cost_usd: Decimal):
        super().__init__(message)
        self.embed_cost_usd = embed_cost_usd


async def kb_search(query: str, top_k: int = 5) -> KbSearchResult:
    """
    Search the KB for chunks semantically similar to the query.

    Returns hits ordered by similarity (highest first). Similarity is
    computed as 1 - cosine_distance, so values in [-1, 1] with 1.0 best.
    """
    if not query.strip():
        return KbSearchResult(hits=[], embed_cost_usd=Decimal("0"), latency_ms=0)

    llm = LLMClient()
    embed_response = await llm.embed(
        model=settings.model_embedding,
        texts=[query],
    )
    try:
        query_vector = embed_response.vectors[0]
        collection = get_kb_collection()
        results = collection.query(
            query_embeddings=[query_vector],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )

        # Chroma returns lists-of-lists (one per query); we sent one query
        ids = results["ids"][0]
        documents = results["documents"][0]
        metadatas = results["metadatas"][0]
        distances = results["distances"][0]

        hits = [
            KbSearchHit(
                chunk_id=ids[i],
                document_id=metadatas[i].get("document_id", ""),
                source=metadatas[i].get("source", ""),
                chunk_index=metadatas[i].get("chunk_index", 0),
                text=documents[i],
                similarity=1.0 - float(distances[i]),  # cosine distance -> similarity
            )
            for i in range(len(ids))
        ]
    except Exception as exc:
        raise KbSearchError(str(exc), embed_response.cost_usd) from exc

    logger.info(
        "kb_search",
        extra={
            "query_chars": len(query),
            "top_k": top_k,
            "n_hits": len(hits),
            "best_similarity": hits[0].similarity if hits else None,
            "embed_cost_usd": str(embed_response.cost_usd),
        },
    )

    return KbSearchResult(
        hits=hits,
        embed_cost_usd=embed_response.cost_usd,
        latency_ms=embed_response.latency_ms,
    )
