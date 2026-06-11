import httpx
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.core import tools


def _resp(status, vector=None):
    r = MagicMock()
    r.status_code = status
    if status == 200:
        r.raise_for_status = MagicMock()
        r.json = MagicMock(return_value={"embedding": {"values": vector or [0.0] * 768}})
    else:
        err = httpx.HTTPStatusError("err", request=MagicMock(), response=MagicMock(status_code=status))
        r.raise_for_status = MagicMock(side_effect=err)
    return r


@pytest.mark.asyncio
async def test_embed_retries_then_succeeds_on_503():
    post = AsyncMock(side_effect=[_resp(503), _resp(503), _resp(200, [1.0] * 768)])
    with patch.object(tools, "_http_client") as client, \
         patch.object(tools.asyncio, "sleep", new=AsyncMock()):  # don't actually wait
        client.post = post
        out = await tools._embed("hello")
    assert out == [1.0] * 768
    assert post.await_count == 3  # two 503s, third succeeds


@pytest.mark.asyncio
async def test_embed_gives_up_after_max_retries():
    post = AsyncMock(return_value=_resp(503))
    with patch.object(tools, "_EMBED_RETRIES", 2), \
         patch.object(tools, "_http_client") as client, \
         patch.object(tools.asyncio, "sleep", new=AsyncMock()):
        client.post = post
        with pytest.raises(httpx.HTTPStatusError):
            await tools._embed("hello")
    assert post.await_count == 3  # initial + 2 retries


@pytest.mark.asyncio
async def test_embed_does_not_retry_4xx():
    post = AsyncMock(return_value=_resp(400))  # bad request — not transient
    with patch.object(tools, "_http_client") as client, \
         patch.object(tools.asyncio, "sleep", new=AsyncMock()):
        client.post = post
        with pytest.raises(httpx.HTTPStatusError):
            await tools._embed("hello")
    assert post.await_count == 1  # no retry on 400
