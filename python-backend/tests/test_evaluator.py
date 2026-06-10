import json
import pytest
from unittest.mock import AsyncMock, patch

from app.core import evaluator


def test_build_prompt_numbers_context():
    prompt = evaluator.build_faithfulness_prompt(
        "q?", "an answer", [{"chunk_text": "alpha"}, {"chunk_text": "beta"}]
    )
    assert "[1] alpha" in prompt and "[2] beta" in prompt
    assert "an answer" in prompt and "q?" in prompt


@pytest.mark.asyncio
async def test_evaluate_pending_skips_rows_without_context():
    rows = [
        {"id": "a", "query": "q", "answer": "", "documents_json": "[]"},
        {"id": "b", "query": "q", "answer": "hi", "documents_json": "[]"},
    ]
    with patch.object(evaluator, "fetch_eval_queue", return_value=rows), \
         patch.object(evaluator, "write_eval_result") as mock_write, \
         patch.object(evaluator, "judge", new=AsyncMock()) as mock_judge:
        result = await evaluator.evaluate_pending()

    assert result == {"evaluated": 0, "skipped": 2, "total": 2}
    mock_judge.assert_not_awaited()
    # both rows written with SKIP verdict
    assert all(call.args[2] == "SKIP" for call in mock_write.call_args_list)


@pytest.mark.asyncio
async def test_evaluate_pending_scores_grounded_row():
    rows = [{
        "id": "c", "query": "what color?", "answer": "blue",
        "documents_json": json.dumps([{"chunk_text": "the sky is blue"}]),
    }]
    verdict = {"score": 9.0, "verdict": "PASS", "issues": []}
    with patch.object(evaluator, "fetch_eval_queue", return_value=rows), \
         patch.object(evaluator, "write_eval_result") as mock_write, \
         patch.object(evaluator, "judge", new=AsyncMock(return_value=verdict)) as mock_judge:
        result = await evaluator.evaluate_pending()

    assert result == {"evaluated": 1, "skipped": 0, "total": 1}
    mock_judge.assert_awaited_once()
    args = mock_write.call_args.args
    assert args[0] == "c" and args[1] == 9.0 and args[2] == "PASS"


@pytest.mark.asyncio
async def test_judge_parses_json_verdict():
    fake = AsyncMock()
    fake.content = 'Sure: {"score": 8, "verdict": "PASS", "issues": ["minor"]}'
    with patch.object(evaluator, "_llm") as mock_llm:
        mock_llm.ainvoke = AsyncMock(return_value=fake)
        out = await evaluator.judge("prompt")
    assert out["score"] == 8.0 and out["verdict"] == "PASS" and out["issues"] == ["minor"]
