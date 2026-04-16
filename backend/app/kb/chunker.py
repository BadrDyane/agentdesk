"""
Token-aware text chunking using tiktoken.
Strategy: paragraph-aware sliding window with token budget per chunk.
"""
from dataclasses import dataclass
from functools import lru_cache

import tiktoken


@lru_cache(maxsize=1)
def _get_encoder():
    """Lazy-load the tiktoken encoder. Cached after first call."""
    return tiktoken.get_encoding("cl100k_base")


@dataclass
class Chunk:
    index: int
    text: str
    token_count: int


def chunk_text(
    text: str,
    target_tokens: int = 400,
    overlap_tokens: int = 50,
) -> list[Chunk]:
    """
    Split text into ~target_tokens chunks with overlap_tokens of overlap.
    """
    if not text.strip():
        return []

    encoder = _get_encoder()
    tokens = encoder.encode(text)
    if len(tokens) <= target_tokens:
        return [Chunk(index=0, text=text, token_count=len(tokens))]

    chunks: list[Chunk] = []
    step = target_tokens - overlap_tokens
    if step <= 0:
        raise ValueError("overlap_tokens must be less than target_tokens")

    for i, start in enumerate(range(0, len(tokens), step)):
        end = min(start + target_tokens, len(tokens))
        chunk_tokens = tokens[start:end]
        chunk_text_str = encoder.decode(chunk_tokens)
        chunks.append(Chunk(index=i, text=chunk_text_str, token_count=len(chunk_tokens)))
        if end >= len(tokens):
            break

    return chunks


def count_tokens(text: str) -> int:
    """Quick utility for token counting elsewhere in the app."""
    return len(_get_encoder().encode(text))