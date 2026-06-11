"""Golden regression suite for product-spec Q&A.

Deterministic quality gate: a curated set of questions with expected (and
forbidden) substrings, run against the live backend. `expect_not_contains` is
what catches cross-product contamination — e.g. the TS-200's answer must not
contain the TS-400's "compatible with oil".

Populate `tests/golden/product_specs.jsonl` after ingesting the target site.
Until then the suite is skipped, so it never blocks CI.
"""

import json
import os
import pathlib

import httpx
import pytest

_FIXTURES = pathlib.Path(__file__).parent / "golden" / "product_specs.jsonl"
_BACKEND = os.getenv("BACKEND_URL", "http://localhost:8000")


def _load_cases() -> list[dict]:
    if not _FIXTURES.exists():
        return []
    cases = []
    for line in _FIXTURES.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            cases.append(json.loads(line))
    return cases


_CASES = _load_cases()


@pytest.mark.skipif(not _CASES, reason="no golden fixtures yet — populate tests/golden/product_specs.jsonl")
@pytest.mark.parametrize("case", _CASES, ids=[c["question"][:50] for c in _CASES])
def test_golden_product_spec(case: dict):
    payload = {"query": case["question"], "source_id": case.get("source_id", "")}
    try:
        resp = httpx.post(f"{_BACKEND}/invoke", json=payload, timeout=60)
    except httpx.HTTPError as e:
        pytest.skip(f"backend not reachable at {_BACKEND}: {e}")

    assert resp.status_code == 200, resp.text
    answer = resp.json()["answer"].lower()

    for needle in case.get("expect_contains", []):
        assert needle.lower() in answer, f"expected {needle!r} in answer:\n{answer}"
    for forbidden in case.get("expect_not_contains", []):
        assert forbidden.lower() not in answer, (
            f"forbidden {forbidden!r} found in answer (cross-product contamination?):\n{answer}"
        )
