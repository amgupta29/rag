import pytest
from unittest.mock import AsyncMock, patch

from app.core import ingest


def test_chunk_text_respects_size_and_overlap():
    words = " ".join(f"w{i}" for i in range(3000))
    with patch.object(ingest, "_CHUNK_SIZE", 1024), patch.object(ingest, "_CHUNK_OVERLAP", 128):
        chunks = ingest.chunk_text(words)
    # step = 896 → ceil(3000/896) = 4 windows
    assert len(chunks) == 4
    assert chunks[0].split()[:1] == ["w0"]
    # overlap: window 2 starts at word 896
    assert chunks[1].split()[0] == "w896"


def test_chunk_text_empty_returns_no_chunks():
    assert ingest.chunk_text("   \x00  \r\n ") == []


@pytest.mark.asyncio
async def test_ingest_text_skips_when_no_text():
    result = await ingest.ingest_text("", source_name="empty.txt")
    assert result["chunks"] == 0


@pytest.mark.asyncio
async def test_ingest_text_embeds_and_upserts():
    with patch.object(ingest, "_embed", AsyncMock(return_value=[0.0] * 768)) as mock_embed, \
         patch.object(ingest, "_qdrant") as mock_qdrant:
        mock_qdrant.upsert = AsyncMock()
        result = await ingest.ingest_text("hello world foo bar", source_name="doc.txt")

    assert result["chunks"] == 1
    assert result["source_name"] == "doc.txt"
    assert mock_embed.await_count == 1
    mock_qdrant.upsert.assert_awaited_once()
