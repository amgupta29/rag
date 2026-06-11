import os
import httpx
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

_GEMINI_API_KEY  = os.getenv("GEMINI_API_KEY", "")
_EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "models/gemini-embedding-001")
_EMBEDDING_DIMS  = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))

# Persistent async client — avoids a new TCP handshake on every embed call
_http_client = httpx.AsyncClient(timeout=30)

# Async Qdrant client — non-blocking, does not hold the event loop
_qdrant = AsyncQdrantClient(
    url=os.getenv("QDRANT_URL", "http://localhost:6333"),
    api_key=os.getenv("QDRANT_API_KEY") or None,
)

_collection = os.getenv("QDRANT_COLLECTION_NAME", "rag_documents")


async def _embed(text: str) -> list[float]:
    """Call Gemini REST API directly with outputDimensionality to match ingestion (768 dims)."""
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/"
        f"{_EMBEDDING_MODEL}:embedContent?key={_GEMINI_API_KEY}"
    )
    payload = {
        "model": _EMBEDDING_MODEL,
        "content": {"parts": [{"text": text}]},
        "outputDimensionality": _EMBEDDING_DIMS,
    }
    resp = await _http_client.post(url, json=payload)
    resp.raise_for_status()
    return resp.json()["embedding"]["values"]


async def vector_search(query: str, top_k: int = 5, source_id: str | None = None) -> list[dict]:
    vector = await _embed(query)
    # Accept either the UUID source_id or the human-readable source_name (filename).
    # Using `should` (OR) so both "HDFC260568826648.pdf" and the UUID work interchangeably.
    search_filter = (
        Filter(should=[
            FieldCondition(key="source_id",   match=MatchValue(value=source_id)),
            FieldCondition(key="source_name", match=MatchValue(value=source_id)),
        ])
        if source_id else None
    )
    hits = await _qdrant.search(
        collection_name=_collection,
        query_vector=vector,
        query_filter=search_filter,
        limit=top_k,
        with_payload=True,
    )
    return [
        {
            "chunk_text":  hit.payload.get("chunk_text", ""),
            "source_name": hit.payload.get("source_name", ""),
            "source_id":   hit.payload.get("source_id", ""),
            "score":       float(hit.score),
        }
        for hit in hits
    ]


async def list_documents() -> list[dict]:
    """Return one entry per unique source_id in the collection."""
    seen: dict[str, dict] = {}
    offset = None
    while True:
        results, next_offset = await _qdrant.scroll(
            collection_name=_collection,
            limit=100,
            offset=offset,
            with_payload=True,
            with_vectors=False,
        )
        for point in results:
            sid = point.payload.get("source_id", "")
            if sid and sid not in seen:
                seen[sid] = {
                    "source_id":   sid,
                    "source_name": point.payload.get("source_name", ""),
                    "ingested_at": point.payload.get("ingested_at", ""),
                }
        if next_offset is None:
            break
        offset = next_offset
    return list(seen.values())


async def purge_points_after(ts: str, dry_run: bool = True) -> int:
    """Count (and unless dry_run, delete) Qdrant points ingested after `ts` (ISO-8601)."""
    from datetime import datetime

    def _after(value: str) -> bool:
        try:
            return datetime.fromisoformat(value) > datetime.fromisoformat(ts)
        except (ValueError, TypeError):
            return False

    ids: list = []
    offset = None
    while True:
        results, offset = await _qdrant.scroll(
            collection_name=_collection,
            limit=256,
            offset=offset,
            with_payload=["ingested_at"],
            with_vectors=False,
        )
        ids.extend(p.id for p in results if _after(p.payload.get("ingested_at", "")))
        if offset is None:
            break

    if ids and not dry_run:
        await _qdrant.delete(collection_name=_collection, points_selector=ids)
    return len(ids)


async def web_search(query: str) -> list[dict]:
    # Placeholder — swap in tavily-python when TAVILY_API_KEY is available
    return [
        {
            "chunk_text":  f"[Web search fallback not configured] Query was: {query}",
            "source_name": "web_fallback",
            "source_id":   "",
            "score":       0.0,
        }
    ]
