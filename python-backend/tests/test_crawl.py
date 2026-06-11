import pytest
from unittest.mock import AsyncMock, patch

from app.core import crawl


def test_normalize_strips_fragment_and_trailing_slash():
    assert crawl._normalize("https://x.com/a/#sec") == "https://x.com/a"
    assert crawl._normalize("https://x.com/a/") == "https://x.com/a"


def test_links_resolves_relative_and_skips_non_http():
    html = """
      <a href="/page2">rel</a>
      <a href="https://x.com/page3">abs</a>
      <a href="mailto:a@x.com">mail</a>
      <a href="javascript:void(0)">js</a>
    """
    links = crawl._links(html, "https://x.com/start")
    assert "https://x.com/page2" in links
    assert "https://x.com/page3" in links
    assert all("mailto" not in l and "javascript" not in l for l in links)


def test_domain_same_for_subpaths():
    assert crawl._domain("https://x.com/a") == crawl._domain("https://x.com/b/c")


class _Resp:
    def __init__(self, html, status=200, ctype="text/html; charset=utf-8"):
        self.text = html
        self.status_code = status
        self.headers = {"content-type": ctype}


@pytest.mark.asyncio
async def test_crawl_follows_same_domain_respects_max_pages():
    pages = {
        "https://x.com": _Resp('<a href="/a">a</a><a href="/b">b</a><a href="https://other.com/c">c</a><p>seed body text here</p>'),
        "https://x.com/a": _Resp("<p>page a body content</p>"),
        "https://x.com/b": _Resp("<p>page b body content</p>"),
    }

    async def fake_get(url):
        return pages[url]

    client = AsyncMock()
    client.get = AsyncMock(side_effect=fake_get)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    ingested = []

    async def fake_ingest(text, source_name, source_id, mime_type):
        ingested.append(source_name)
        return {"chunks": 1}

    with patch.object(crawl.httpx, "AsyncClient", return_value=client), \
         patch.object(crawl, "ingest_text", side_effect=fake_ingest), \
         patch.object(crawl.trafilatura, "extract", side_effect=lambda html, **k: "extracted text"):
        result = await crawl.crawl_and_ingest("https://x.com", max_depth=1, max_pages=10)

    # crawled seed + 2 same-domain children, never other.com
    assert result["pages"] == 3
    assert "https://other.com/c" not in ingested
    assert result["domain"] == "x.com"


@pytest.mark.asyncio
async def test_crawl_clamps_to_ceilings():
    client = AsyncMock()
    client.get = AsyncMock(return_value=_Resp("<p>x</p>"))
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    with patch.object(crawl, "_DEPTH_CEILING", 3), patch.object(crawl, "_PAGES_CEILING", 10), \
         patch.object(crawl.httpx, "AsyncClient", return_value=client), \
         patch.object(crawl, "ingest_text", new=AsyncMock(return_value={"chunks": 1})), \
         patch.object(crawl.trafilatura, "extract", side_effect=lambda html, **k: "t"):
        result = await crawl.crawl_and_ingest("https://x.com", max_depth=99, max_pages=99999)

    assert result["depth"] == 3 and result["max_pages"] == 10
    assert "max_depth" in result["clamped"] and "max_pages" in result["clamped"]


@pytest.mark.asyncio
async def test_survey_maps_without_ingesting():
    pages = {
        "https://x.com": _Resp('<a href="/a">a</a><a href="/b">b</a><p>seed</p>'),
        "https://x.com/a": _Resp("<p>page a</p>"),
        "https://x.com/b": _Resp("<p>page b</p>"),
    }
    client = AsyncMock()
    client.get = AsyncMock(side_effect=lambda url: pages[url])
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    ingest = AsyncMock(return_value={"chunks": 1})
    with patch.object(crawl.httpx, "AsyncClient", return_value=client), \
         patch.object(crawl, "ingest_text", ingest), \
         patch.object(crawl.trafilatura, "extract", side_effect=lambda html, **k: "text"):
        result = await crawl.crawl_and_ingest("https://x.com", max_depth=1, max_pages=10, survey=True)

    assert result["mode"] == "survey"
    assert result["mapped"] == 3 and result["with_text"] == 3
    ingest.assert_not_awaited()           # survey never embeds/stores
    assert "/" in result["sections"] or result["sections"]  # sections present


@pytest.mark.asyncio
async def test_crawl_reports_skip_reasons():
    client = AsyncMock()
    client.get = AsyncMock(return_value=_Resp("<p>x</p>", status=503))
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    with patch.object(crawl.httpx, "AsyncClient", return_value=client), \
         patch.object(crawl, "ingest_text", new=AsyncMock(return_value={"chunks": 1})):
        result = await crawl.crawl_and_ingest("https://x.com", max_depth=0, max_pages=5)

    assert result["pages"] == 0
    assert result["skipped"]["bad_status"] == 1
    assert "note" in result


@pytest.mark.asyncio
async def test_crawl_caps_at_max_pages():
    resp = _Resp('<a href="/a">a</a><a href="/b">b</a><a href="/c">c</a><p>body</p>')
    client = AsyncMock()
    client.get = AsyncMock(return_value=resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    with patch.object(crawl.httpx, "AsyncClient", return_value=client), \
         patch.object(crawl, "ingest_text", new=AsyncMock(return_value={"chunks": 1})), \
         patch.object(crawl.trafilatura, "extract", side_effect=lambda html, **k: "text"):
        result = await crawl.crawl_and_ingest("https://x.com", max_depth=3, max_pages=2)

    assert result["pages"] == 2
