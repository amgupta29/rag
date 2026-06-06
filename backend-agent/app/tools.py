import os
import httpx
from qdrant_client import QdrantClient

_GEMINI_API_KEY  = os.getenv("GEMINI_API_KEY", "")
_EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "models/gemini-embedding-001")
_EMBEDDING_DIMS  = int(os.getenv("EMBEDDING_DIMENSIONS", "768"))

_qdrant_client = QdrantClient(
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
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()["embedding"]["values"]


async def vector_search(query: str, top_k: int = 5) -> list[dict]:
    vector = await _embed(query)
    hits = _qdrant_client.search(
        collection_name=_collection,
        query_vector=vector,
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


async def web_search(query: str) -> list[dict]:
    # Placeholder — swap in tavily-python or langchain_community.tools.TavilySearchResults
    # when a TAVILY_API_KEY is available in the environment.
    return [
        {
            "chunk_text":  f"[Web search fallback not configured] Query was: {query}",
            "source_name": "web_fallback",
            "source_id":   "",
            "score":       0.0,
        }
    ]
