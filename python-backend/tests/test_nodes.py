import pytest
from unittest.mock import AsyncMock, patch


@pytest.mark.asyncio
async def test_rewrite_query_returns_string():
    from app.agent.nodes import rewrite_query

    mock_response = AsyncMock()
    mock_response.content = "  optimised search query  "

    with patch("app.agent.nodes._llm") as mock_llm:
        mock_chain = AsyncMock()
        mock_chain.ainvoke = AsyncMock(return_value=mock_response)
        mock_llm.__or__ = lambda self, other: mock_chain

        result = await rewrite_query({"query": "what is langraph?"})

    assert isinstance(result["rewritten_query"], str)
    assert result["rewritten_query"] == "optimised search query"


@pytest.mark.asyncio
async def test_grade_documents_empty_docs_returns_irrelevant():
    from app.agent.nodes import grade_documents

    result = await grade_documents({"documents": [], "query": "anything"})
    assert result["documents_relevant"] is False


@pytest.mark.asyncio
async def test_grade_hallucination_yes_path():
    from app.agent.nodes import grade_hallucination

    mock_response = AsyncMock()
    mock_response.content = "yes"

    with patch("app.agent.nodes._llm") as mock_llm:
        mock_chain = AsyncMock()
        mock_chain.ainvoke = AsyncMock(return_value=mock_response)
        mock_llm.__or__ = lambda self, other: mock_chain

        result = await grade_hallucination({
            "documents": [{"chunk_text": "The sky is blue."}],
            "answer": "The sky is blue."
        })

    assert result["grounded"] is True
