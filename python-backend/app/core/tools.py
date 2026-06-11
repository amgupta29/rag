import asyncio
import math
import os
import random
import re
import httpx
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

_GEMINI_API_KEY  = os.getenv("GEMINI_API_KEY", "")
_EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "models/gemini-embedding-001")
_EMBEDDING_DIMS  = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))

# Hybrid search: blend dense (semantic) ranking with a keyword leg so the page
# that literally contains the query's terms surfaces even when semantically
# crowded out (e.g. "SCADA" buried under near-identical "DCS" content).
_HYBRID     = os.getenv("HYBRID_SEARCH", "true").lower() in ("1", "true", "yes")
_CANDIDATES = int(os.getenv("HYBRID_CANDIDATES", "20"))
_RRF_K = 60
_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "what", "which", "who", "how",
    "why", "when", "where", "of", "for", "to", "in", "on", "and", "or", "does",
    "do", "did", "with", "by", "this", "that", "it", "as", "at", "be", "used", "use",
}

# Persistent async client — avoids a new TCP handshake on every embed call
_http_client = httpx.AsyncClient(timeout=30)

# Async Qdrant client — non-blocking, does not hold the event loop
_qdrant = AsyncQdrantClient(
    url=os.getenv("QDRANT_URL", "http://localhost:6333"),
    api_key=os.getenv("QDRANT_API_KEY") or None,
)

_collection = os.getenv("QDRANT_COLLECTION_NAME", "rag_documents")

_EMBED_RETRIES = int(os.getenv("EMBED_MAX_RETRIES", "4"))
_RETRY_STATUS = {429, 500, 502, 503, 504}  # transient — Gemini overload/rate-limit


async def _embed(text: str) -> list[float]:
    """Embed via Gemini REST, retrying transient errors (503/429/timeouts) with backoff
    so a momentary API hiccup doesn't abort a whole ingestion."""
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/"
        f"{_EMBEDDING_MODEL}:embedContent?key={_GEMINI_API_KEY}"
    )
    payload = {
        "model": _EMBEDDING_MODEL,
        "content": {"parts": [{"text": text}]},
        "outputDimensionality": _EMBEDDING_DIMS,
    }
    for attempt in range(_EMBED_RETRIES + 1):
        try:
            resp = await _http_client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()["embedding"]["values"]
        except httpx.HTTPStatusError as e:
            if e.response.status_code not in _RETRY_STATUS or attempt == _EMBED_RETRIES:
                raise
        except httpx.TransportError:  # timeouts, connection resets
            if attempt == _EMBED_RETRIES:
                raise
        await asyncio.sleep(min(8.0, 2 ** attempt) + random.uniform(0, 0.5))


def _source_filter(source_id: str | None) -> Filter | None:
    # Accept either the UUID source_id or the human-readable source_name.
    if not source_id:
        return None
    return Filter(should=[
        FieldCondition(key="source_id",   match=MatchValue(value=source_id)),
        FieldCondition(key="source_name", match=MatchValue(value=source_id)),
    ])


def _keywords(query: str) -> list[str]:
    toks = re.findall(r"[a-z0-9]+", query.lower())
    return [t for t in toks if len(t) > 2 and t not in _STOPWORDS]


def _keyword_rank(points: list, kws: list[str]) -> list:
    """Re-rank candidates by IDF-weighted keyword coverage. Rare query terms
    (e.g. 'scada') dominate; common ones ('system') barely move the needle —
    so the chunk that actually contains the discriminating word rises."""
    n = len(points) or 1
    df = {kw: sum(1 for p in points if kw in p.payload.get("chunk_text", "").lower()) for kw in kws}
    idf = {kw: math.log((n + 1) / (df[kw] + 1)) + 1.0 for kw in kws}

    def score(p) -> float:
        text = p.payload.get("chunk_text", "").lower()
        return sum(idf[kw] for kw in kws if kw in text)

    return sorted((p for p in points if score(p) > 0), key=score, reverse=True)


def _rrf(rankings: list[list], k: int = _RRF_K) -> list:
    """Reciprocal Rank Fusion — combine multiple ranked lists into one."""
    scores: dict = {}
    points: dict = {}
    for ranking in rankings:
        for rank, p in enumerate(ranking):
            scores[p.id] = scores.get(p.id, 0.0) + 1.0 / (k + rank + 1)
            points[p.id] = p
    return sorted(points.values(), key=lambda p: scores[p.id], reverse=True)


def _fmt(p) -> dict:
    return {
        "chunk_text":  p.payload.get("chunk_text", ""),
        "source_name": p.payload.get("source_name", ""),
        "source_id":   p.payload.get("source_id", ""),
        "score":       float(p.score),
    }


async def vector_search(query: str, top_k: int = 5, source_id: str | None = None) -> list[dict]:
    vector = await _embed(query)
    src = _source_filter(source_id)
    limit = max(_CANDIDATES, top_k) if _HYBRID else top_k

    dense = await _qdrant.search(
        collection_name=_collection, query_vector=vector,
        query_filter=src, limit=limit, with_payload=True,
    )

    kws = _keywords(query) if _HYBRID else []
    if not kws:
        return [_fmt(h) for h in dense[:top_k]]

    # Fuse the dense ranking with a keyword re-ranking of the same candidates.
    kw_ranked = _keyword_rank(dense, kws)
    return [_fmt(p) for p in _rrf([dense, kw_ranked])[:top_k]]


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
