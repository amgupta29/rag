from types import SimpleNamespace
import pytest
from unittest.mock import AsyncMock, patch

from app.agent import nodes


@pytest.mark.asyncio
async def test_resolve_scope_never_blocks():
    out = await nodes.resolve_scope({"query": "anything"})
    assert out["needs_clarification"] is False
    assert out["available_documents"] == []


@pytest.mark.asyncio
async def test_retrieve_documents_passes_source_id_and_returns_docs():
    hits = [{"chunk_text": "c", "source_name": "a.pdf", "source_id": "1"}]
    with patch.object(nodes, "vector_search", new=AsyncMock(return_value=hits)) as mvs:
        out = await nodes.retrieve_documents({"query": "q", "source_id": "a.pdf"})

    assert out["documents"] == hits
    mvs.assert_awaited_once()
    assert mvs.await_args.kwargs["source_id"] == "a.pdf"


@pytest.mark.asyncio
async def test_retrieve_documents_blank_source_id_becomes_none():
    with patch.object(nodes, "vector_search", new=AsyncMock(return_value=[])) as mvs:
        await nodes.retrieve_documents({"query": "q", "source_id": ""})
    assert mvs.await_args.kwargs["source_id"] is None


@pytest.mark.asyncio
async def test_request_clarification_lists_available_documents():
    out = await nodes.request_clarification(
        {"available_documents": [{"source_name": "a.pdf"}, {"source_name": "b.pdf"}]}
    )
    assert "a.pdf" in out["answer"] and "b.pdf" in out["answer"]
    assert out["grounded"] is True
    assert out["sources"] == []


class _Pipe:
    """Stand-in for the prompt so `_generate_prompt | _llm` yields our mock chain."""
    def __init__(self, chain):
        self._chain = chain

    def __or__(self, other):
        return self._chain


@pytest.mark.asyncio
async def test_generate_answer_strips_and_builds_sources():
    docs = [{"chunk_text": "alpha", "source_name": "a.pdf", "source_id": "1"}]
    chain = AsyncMock()
    chain.ainvoke = AsyncMock(return_value=SimpleNamespace(content="  the answer  "))

    with patch.object(nodes, "_generate_prompt", _Pipe(chain)):
        out = await nodes.generate_answer({"documents": docs, "query": "q"})

    assert out["answer"] == "the answer"
    assert out["grounded"] is True
    assert out["sources"] == [{"index": 1, "source_name": "a.pdf", "source_id": "1"}]
