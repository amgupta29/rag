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
async def test_evaluate_pending_runs_all_metrics_and_writes_them():
    rows = [{
        "id": "c", "query": "what color?", "answer": "blue",
        "documents_json": json.dumps([{"chunk_text": "the sky is blue", "source_name": "sky.txt"}]),
    }]
    verdict = {"score": 9.0, "verdict": "PASS", "issues": []}
    with patch.object(evaluator, "fetch_eval_queue", return_value=rows), \
         patch.object(evaluator, "write_eval_result") as mock_write, \
         patch.object(evaluator, "judge", new=AsyncMock(return_value=verdict)) as mock_judge:
        result = await evaluator.evaluate_pending()

    assert result == {"evaluated": 1, "skipped": 0, "total": 1}
    # one judge call per metric
    assert mock_judge.await_count == len(evaluator._METRICS)
    args, kwargs = mock_write.call_args.args, mock_write.call_args.kwargs
    assert args[0] == "c" and args[1] == 9.0 and args[2] == "PASS"
    stored = json.loads(kwargs["eval_metrics"])
    assert set(stored) == set(evaluator._METRICS)


@pytest.mark.asyncio
async def test_evaluate_row_overall_fails_if_any_metric_fails():
    async def fake_judge(prompt):
        # attribution fails, the rest pass
        if "ATTRIBUTION" in prompt:
            return {"score": 2.0, "verdict": "FAIL", "issues": ["wrong product"]}
        return {"score": 9.0, "verdict": "PASS", "issues": []}

    with patch.object(evaluator, "judge", new=fake_judge):
        out = await evaluator.evaluate_row(
            "max temp of TS-200?", "The TS-200 max temp is 400C",
            [{"chunk_text": "...", "product_name": "TS-400"}],
        )
    assert out["overall"] == "FAIL"
    assert out["metrics"]["attribution"]["verdict"] == "FAIL"
    assert "attribution: wrong product" in out["issues"]


@pytest.mark.asyncio
async def test_judge_parses_json_verdict():
    fake = AsyncMock()
    fake.content = 'Sure: {"score": 8, "verdict": "PASS", "issues": ["minor"]}'
    with patch.object(evaluator, "_llm") as mock_llm:
        mock_llm.ainvoke = AsyncMock(return_value=fake)
        out = await evaluator.judge("prompt")
    assert out["score"] == 8.0 and out["verdict"] == "PASS" and out["issues"] == ["minor"]
