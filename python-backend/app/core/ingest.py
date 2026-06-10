"""Document ingestion — chunk, embed, and upsert into Qdrant.

Ported from the n8n ingestion-pipeline-upload workflow so the backend owns
the full ingestion path with no external orchestrator.
"""

import asyncio
import os
import uuid
from datetime import datetime, timezone
from io import BytesIO

from pypdf import PdfReader
from qdrant_client.models import PointStruct

from app.core.tools import _embed, _qdrant, _collection

_CHUNK_SIZE    = int(os.getenv("CHUNK_SIZE", "1024"))
_CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "128"))
_EMBED_CONCURRENCY = int(os.getenv("EMBED_CONCURRENCY", "5"))


def extract_pdf_text(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages)


def chunk_text(text: str) -> list[str]:
    """Word-window chunker matching the original n8n logic (size/overlap in words)."""
    cleaned = text.replace("\x00", "").replace("\r\n", "\n").strip()
    words = [w for w in cleaned.split() if w]
    if not words:
        return []
    chunks, pos = [], 0
    step = max(1, _CHUNK_SIZE - _CHUNK_OVERLAP)
    while pos < len(words):
        chunks.append(" ".join(words[pos : pos + _CHUNK_SIZE]))
        pos += step
    return chunks


async def _embed_all(chunks: list[str]) -> list[list[float]]:
    """Embed chunks with bounded concurrency to avoid Gemini rate limits."""
    sem = asyncio.Semaphore(_EMBED_CONCURRENCY)

    async def one(text: str) -> list[float]:
        async with sem:
            return await _embed(text)

    return await asyncio.gather(*(one(c) for c in chunks))


async def ingest_text(
    text: str,
    source_name: str,
    source_id: str = "",
    mime_type: str = "text/plain",
) -> dict:
    """Chunk → embed → upsert. Returns an ingestion summary."""
    source_id = source_id or str(uuid.uuid4())
    ingested_at = datetime.now(timezone.utc).isoformat()

    chunks = chunk_text(text)
    if not chunks:
        return {"source_id": source_id, "source_name": source_name, "chunks": 0,
                "skipped": "no extractable text"}

    vectors = await _embed_all(chunks)
    points = [
        PointStruct(
            id=str(uuid.uuid4()),
            vector=vec,
            payload={
                "chunk_text":  chunk,
                "chunk_index": idx,
                "source_name": source_name,
                "source_id":   source_id,
                "mime_type":   mime_type,
                "ingested_at": ingested_at,
            },
        )
        for idx, (chunk, vec) in enumerate(zip(chunks, vectors))
    ]
    await _qdrant.upsert(collection_name=_collection, points=points, wait=True)

    return {"source_id": source_id, "source_name": source_name,
            "chunks": len(points), "ingested_at": ingested_at}
