"""
Seed the Heliograph KB from docs/kb/*.md.
Run with:  python -m app.scripts.seed_kb
"""
import asyncio
from pathlib import Path

from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.kb.ingest import IngestError, ingest_document

# Resolve docs/kb relative to project root (backend/.. / docs/kb)
# In-container: /docs/kb via bind mount. Local: ../../../docs/kb from this file.
_IN_CONTAINER = Path("/docs/kb")
KB_DIR = _IN_CONTAINER if _IN_CONTAINER.exists() else Path(__file__).resolve().parents[3] / "docs" / "kb"


async def main() -> None:
    configure_logging("INFO")

    if not KB_DIR.is_dir():
        raise SystemExit(f"KB directory not found: {KB_DIR}")

    md_files = sorted(KB_DIR.glob("*.md"))
    if not md_files:
        raise SystemExit(f"No .md files in {KB_DIR}")

    session = SessionLocal()
    try:
        ingested = 0
        skipped = 0
        for path in md_files:
            text = path.read_text(encoding="utf-8")
            try:
                doc = await ingest_document(
                    session=session,
                    source=path.name,
                    text=text,
                )
                print(f"Ingested {path.name} -> {doc.id} ({doc.chunk_count} chunks)")
                ingested += 1
            except IngestError as e:
                print(f"Skipped {path.name}: {e}")
                skipped += 1

        print(f"\nDone. Ingested: {ingested}, Skipped: {skipped}")
    finally:
        session.close()


if __name__ == "__main__":
    asyncio.run(main())