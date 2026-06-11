import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.core import tools


class _Point:
    def __init__(self, pid, ingested_at):
        self.id = pid
        self.payload = {"ingested_at": ingested_at}


@pytest.mark.asyncio
async def test_purge_points_after_dry_run_counts_only():
    pts = [
        _Point("a", "2026-06-10T10:00:00+00:00"),  # before
        _Point("b", "2026-06-11T12:00:00+00:00"),  # after
        _Point("c", "2026-06-11T13:00:00+00:00"),  # after
    ]
    qdrant = MagicMock()
    qdrant.scroll = AsyncMock(return_value=(pts, None))
    qdrant.delete = AsyncMock()

    with patch.object(tools, "_qdrant", qdrant):
        n = await tools.purge_points_after("2026-06-11T00:00:00+00:00", dry_run=True)

    assert n == 2
    qdrant.delete.assert_not_awaited()  # dry run never deletes


@pytest.mark.asyncio
async def test_purge_points_after_deletes_matching_ids():
    pts = [
        _Point("a", "2026-06-10T10:00:00+00:00"),
        _Point("b", "2026-06-11T12:00:00+00:00"),
    ]
    qdrant = MagicMock()
    qdrant.scroll = AsyncMock(return_value=(pts, None))
    qdrant.delete = AsyncMock()

    with patch.object(tools, "_qdrant", qdrant):
        n = await tools.purge_points_after("2026-06-11T00:00:00+00:00", dry_run=False)

    assert n == 1
    qdrant.delete.assert_awaited_once()
    assert qdrant.delete.await_args.kwargs["points_selector"] == ["b"]
