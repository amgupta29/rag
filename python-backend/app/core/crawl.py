"""Web-crawl ingestion — BFS crawl within a domain, extract main text, ingest.

Built fresh (not ported from n8n): trafilatura handles boilerplate/entity
decoding, and the chunk→embed→upsert path is reused from app.core.ingest.
"""

import logging
import os
import uuid
from collections import Counter, deque
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
import trafilatura
from selectolax.parser import HTMLParser
from tld import get_fld

from app.core.ingest import ingest_text

_log = logging.getLogger("rag.crawl")

_MAX_DEPTH = int(os.getenv("WEB_CRAWL_MAX_DEPTH", "2"))        # default when caller omits it
_MAX_PAGES = int(os.getenv("WEB_CRAWL_MAX_PAGES", "100"))
_DEPTH_CEILING = int(os.getenv("WEB_CRAWL_DEPTH_CEILING", "5"))    # hard cap; requests are clamped to this
_PAGES_CEILING = int(os.getenv("WEB_CRAWL_PAGES_CEILING", "500"))
_UA = "rag_v0.2-crawler/1.0"


def _domain(url: str) -> str | None:
    return get_fld(url, fail_silently=True) or (urlparse(url).netloc or None)


def _normalize(url: str) -> str:
    """Drop the fragment so #a and #b aren't crawled as distinct pages."""
    return urldefrag(url)[0].rstrip("/")


def _section_of(url: str, depth: int = 3) -> str:
    """Group a URL by its first few path segments, e.g. /final-control/catalog/solutions."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    return "/" + "/".join(parts[:depth]) if parts else "/"


def _links(html: str, base_url: str) -> list[str]:
    out = []
    for a in HTMLParser(html).css("a[href]"):
        href = a.attributes.get("href")
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        out.append(_normalize(urljoin(base_url, href)))
    return out


async def crawl_and_ingest(
    seed_url: str,
    max_depth: int | None = None,
    max_pages: int | None = None,
    survey: bool = False,
) -> dict:
    """Crawl within a domain. survey=True maps the link graph (counts, sections,
    how many pages have extractable text) WITHOUT embedding or storing anything —
    use it to size a section before committing to a real ingest."""
    req_depth = _MAX_DEPTH if max_depth is None else max_depth
    req_pages = _MAX_PAGES if max_pages is None else max_pages
    # Hard ceilings: a request can ask for less, never more — caps cost and
    # stops a runaway crawl regardless of what the UI or a direct call sends.
    max_depth = max(0, min(req_depth, _DEPTH_CEILING))
    max_pages = max(1, min(req_pages, _PAGES_CEILING))
    clamped = {}
    if max_depth != req_depth:
        clamped["max_depth"] = f"{req_depth} → {max_depth} (ceiling {_DEPTH_CEILING})"
    if max_pages != req_pages:
        clamped["max_pages"] = f"{req_pages} → {max_pages} (ceiling {_PAGES_CEILING})"
    if clamped:
        _log.warning("crawl request clamped to ceilings: %s", clamped)

    seed = _normalize(seed_url)
    root_domain = _domain(seed)
    if not root_domain:
        return {"seed_url": seed_url, "error": "could not parse domain", "pages": 0}

    crawl_id = str(uuid.uuid4())
    visited: set[str] = set()
    queue: deque[tuple[str, int]] = deque([(seed, 0)])
    pages = chunks = 0
    skipped = {"http_error": 0, "bad_status": 0, "not_html": 0, "no_text": 0, "ingest_error": 0}
    surveyed: list[tuple[str, bool]] = []  # (url, has_extractable_text) — survey mode only

    async with httpx.AsyncClient(
        follow_redirects=True, timeout=30, headers={"User-Agent": _UA}
    ) as client:
        while queue and len(visited) < max_pages:
            url, depth = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            try:
                resp = await client.get(url)
            except httpx.HTTPError as e:
                _log.warning("crawl fetch failed %s: %s", url, e)
                skipped["http_error"] += 1
                continue
            if resp.status_code != 200:
                _log.warning("crawl skipped %s: HTTP %s", url, resp.status_code)
                skipped["bad_status"] += 1
                continue
            if "text/html" not in resp.headers.get("content-type", ""):
                skipped["not_html"] += 1
                continue

            html = resp.text
            text = trafilatura.extract(html, include_comments=False, include_tables=True)
            has_text = bool(text and text.strip())

            if survey:
                surveyed.append((url, has_text))
                if len(surveyed) % 25 == 0:
                    _log.info("survey %s: %d mapped (%d queued)", root_domain, len(surveyed), len(queue))
            elif has_text:
                try:
                    result = await ingest_text(
                        text, source_name=url, source_id=crawl_id, mime_type="text/html"
                    )
                    pages += 1
                    chunks += result.get("chunks", 0)
                    _log.info("crawl %s: %d/%d pages (%d queued) ← %s",
                              root_domain, pages, max_pages, len(queue), url[-60:])
                except Exception as e:  # embedding/upsert failed even after retries — skip, don't abort
                    _log.warning("crawl ingest failed %s: %s", url, e)
                    skipped["ingest_error"] += 1
            else:
                skipped["no_text"] += 1

            if depth < max_depth:
                for link in _links(html, url):
                    if link not in visited and _domain(link) == root_domain:
                        queue.append((link, depth + 1))

    if survey:
        with_text = sum(1 for _, t in surveyed if t)
        sections = Counter(_section_of(u) for u, _ in surveyed)
        report = {
            "mode": "survey",
            "seed_url": seed,
            "domain": root_domain,
            "depth": max_depth,
            "mapped": len(surveyed),
            "with_text": with_text,        # pages a real crawl would ingest
            "no_text": len(surveyed) - with_text,  # JS-rendered / empty
            "queued_remaining": len(queue),
            "truncated": len(queue) > 0,   # hit the page budget — section is bigger than this
            "sections": dict(sections.most_common(15)),
        }
        if clamped:
            report["clamped"] = clamped
        _log.info("survey complete: mapped=%d with_text=%d remaining=%d",
                  len(surveyed), with_text, len(queue))
        return report

    summary = {
        "crawl_id": crawl_id,
        "seed_url": seed,
        "domain": root_domain,
        "depth": max_depth,
        "max_pages": max_pages,
        "pages": pages,
        "chunks": chunks,
        "skipped": {k: v for k, v in skipped.items() if v},  # only non-zero reasons
        "fetched": len(visited),
    }
    if clamped:
        summary["clamped"] = clamped
    if not pages:
        summary["note"] = "no pages ingested — check 'skipped' for why (e.g. site down, off-domain, or no extractable text)"
    _log.info("web crawl complete: %s", summary)
    return summary
