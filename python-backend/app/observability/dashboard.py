"""
HTML dashboard for browsing the RAG query log and faithfulness eval results.
Served at GET /dashboard — no auth, read-only.
"""

from __future__ import annotations
import html
import json

# Plain string (not in the f-string template) so CSS braces don't need escaping.
_DOC_STYLE = """<style>
#doc-content { color:#374151; font-size:14px; line-height:1.6; }
#doc-content h1 { font-size:20px; font-weight:600; margin:.6rem 0 .5rem; color:#111827; }
#doc-content h2 { font-size:16px; font-weight:600; margin:1.1rem 0 .4rem; color:#1f2937; border-top:1px solid #f1f1f1; padding-top:.6rem; }
#doc-content h3 { font-size:14px; font-weight:600; margin:.8rem 0 .3rem; }
#doc-content p { margin:.5rem 0; }
#doc-content ul, #doc-content ol { margin:.4rem 0 .4rem 1.2rem; list-style:disc; }
#doc-content li { margin:.2rem 0; }
#doc-content code { background:#f3f4f6; padding:.1rem .3rem; border-radius:4px; font-size:12px; font-family:ui-monospace,monospace; }
#doc-content pre { background:#111827; color:#e5e7eb; padding:.8rem; border-radius:8px; overflow:auto; font-size:12px; }
#doc-content pre code { background:none; padding:0; color:inherit; }
#doc-content table { border-collapse:collapse; width:100%; margin:.6rem 0; font-size:13px; display:block; overflow-x:auto; }
#doc-content th, #doc-content td { border:1px solid #e5e7eb; padding:.35rem .6rem; text-align:left; vertical-align:top; }
#doc-content th { background:#f9fafb; font-weight:600; }
#doc-content a { color:#4f46e5; text-decoration:underline; }
#doc-content del { color:#9ca3af; }
#doc-content hr { border:0; border-top:1px solid #e5e7eb; margin:1rem 0; }
#doc-content blockquote { border-left:3px solid #e5e7eb; padding-left:.8rem; color:#6b7280; margin:.5rem 0; }
</style>"""


def _esc(v: object) -> str:
    return html.escape(str(v or ""))


def _docs_panel() -> str:
    btn = "px-3 py-1.5 rounded-lg text-sm font-medium bg-white text-gray-700 border border-gray-200 hover:bg-gray-50 transition"
    return (
        '<details class="mt-8">'
        '<summary class="cursor-pointer text-sm font-semibold text-gray-700 uppercase tracking-wide select-none">'
        'Docs — roadmap, changelog &amp; architecture</summary>'
        '<div class="mt-3">'
        '<div class="flex gap-2 mb-3 flex-wrap">'
        f'<button onclick="loadDoc(\'roadmap\')" class="{btn}">Roadmap</button>'
        f'<button onclick="loadDoc(\'changelog\')" class="{btn}">Changelog</button>'
        f'<button onclick="loadDoc(\'architecture\')" class="{btn}">Architecture</button>'
        '</div>'
        '<div id="doc-content" class="bg-white rounded-xl border border-gray-200 shadow-sm px-5 py-4 text-sm text-gray-400">Pick a doc above.</div>'
        '</div></details>'
    )


def _verdict_badge(verdict: str) -> str:
    colors = {
        "PASS": ("bg-green-100 text-green-800 border border-green-300", "PASS"),
        "FAIL": ("bg-red-100 text-red-800 border border-red-300", "FAIL"),
        "SKIP": ("bg-gray-100 text-gray-500 border border-gray-200", "SKIP"),
    }
    cls, label = colors.get(verdict, ("bg-yellow-100 text-yellow-800 border border-yellow-300", "Pending"))
    return f'<span class="inline-block px-2 py-0.5 rounded text-xs font-semibold {cls}">{label}</span>'


def _score_bar(score: float | None) -> str:
    if score is None:
        return '<span class="text-gray-400 text-xs">—</span>'
    pct = int(score * 10)
    color = "bg-green-500" if score >= 7 else ("bg-yellow-400" if score >= 4 else "bg-red-500")
    return (
        f'<div class="flex items-center gap-1.5">'
        f'<div class="w-16 h-1.5 bg-gray-200 rounded-full overflow-hidden">'
        f'<div class="{color} h-full rounded-full" style="width:{pct}%"></div></div>'
        f'<span class="text-xs font-mono font-semibold">{score:.1f}</span>'
        f'</div>'
    )


def _metrics_cell(eval_metrics_raw: str, fallback_score: float | None) -> str:
    if not eval_metrics_raw:
        return _score_bar(fallback_score)
    try:
        m = json.loads(eval_metrics_raw)
    except Exception:
        return _score_bar(fallback_score)
    abbr = {"faithfulness": "F", "relevance": "R", "context": "C", "attribution": "A"}
    chips = []
    for key, label in abbr.items():
        if key not in m:
            continue
        s = m[key].get("score")
        s = 0 if s is None else s
        color = "green" if s >= 7 else ("yellow" if s >= 4 else "red")
        chips.append(
            f'<span title="{key}: {s}" class="px-1.5 py-0.5 rounded text-xs font-mono '
            f'bg-{color}-100 text-{color}-800">{label}{int(s)}</span>'
        )
    return f'<div class="flex gap-1 flex-wrap">{"".join(chips)}</div>' if chips else _score_bar(fallback_score)


def _truncate(text: str, n: int = 120) -> str:
    text = str(text or "")
    if len(text) <= n:
        return _esc(text)
    return _esc(text[:n]) + '<span class="text-gray-400">…</span>'


def _issues_cell(eval_metrics_raw: str, fallback_issues: str) -> str:
    """Per-metric failure reasons. Surfaces which metric failed and the judge's why."""
    if eval_metrics_raw:
        try:
            m = json.loads(eval_metrics_raw)
            abbr = {"faithfulness": "F", "relevance": "R", "context": "C", "attribution": "A"}
            lines = []
            for key, label in abbr.items():
                md = m.get(key)
                if not md:
                    continue
                issues = md.get("issues", [])
                failed = md.get("verdict") == "FAIL"
                if not (failed or issues):
                    continue
                why = "; ".join(_esc(i) for i in issues) or "failed (no detail)"
                tone = "red" if failed else "gray"
                lines.append(
                    f'<div class="text-xs leading-snug mb-0.5">'
                    f'<span class="font-mono px-1 rounded bg-{tone}-100 text-{tone}-700">{label}</span> '
                    f'<span class="text-gray-600">{why}</span></div>'
                )
            if lines:
                return "".join(lines)
            return '<span class="text-gray-300">—</span>'
        except Exception:
            pass
    if not fallback_issues:
        return '<span class="text-gray-300">—</span>'
    return f'<span class="text-xs text-gray-600">{_esc(fallback_issues)}</span>'


def _run_id_cell(run_id: str) -> str:
    if not run_id:
        return '<span class="text-gray-300">—</span>'
    short = run_id[:8] + "…"
    return (
        f'<span class="font-mono text-xs text-indigo-700 cursor-pointer" '
        f'title="{_esc(run_id)}" '
        f'onclick="navigator.clipboard.writeText(\'{_esc(run_id)}\').then(()=>this.textContent=\'copied!\').then(()=>setTimeout(()=>this.textContent=\'{short}\',1200))">'
        f'{short}</span>'
    )


def _service_card(s: dict) -> str:
    ok = s["ok"]
    dot = "bg-green-500" if ok else "bg-gray-300"
    txt = "text-green-700" if ok else "text-gray-500"
    url = s.get("url")
    path = s.get("path")
    if url:
        shown = url.split("://", 1)[-1]
        locator = (
            f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer" '
            f'class="font-mono text-[11px] text-indigo-600 hover:underline break-all">{_esc(shown)}</a>'
        )
    elif path:
        locator = f'<span class="font-mono text-[11px] text-gray-400 break-all">{_esc(path)}</span>'
    else:
        locator = '<span class="text-[11px] text-gray-300">—</span>'
    return (
        '<div class="bg-white rounded-lg border border-gray-200 px-3 py-2">'
        f'<div class="flex items-center gap-1.5 text-xs font-medium {txt}">'
        f'<span class="w-2 h-2 rounded-full {dot}"></span>{_esc(s["label"])} · {_esc(s["state"])}</div>'
        f'<div class="mt-0.5">{locator}</div>'
        '</div>'
    )


def _section(title: str) -> str:
    return f'<h2 class="text-sm font-semibold text-gray-700 uppercase tracking-wide mt-8 mb-3">{title}</h2>'


def _logs_panel() -> str:
    return (
        '<details id="logs-details" class="mb-6">'
        '<summary class="cursor-pointer text-sm font-semibold text-gray-700 uppercase tracking-wide select-none">'
        'Live logs <span class="text-xs font-normal text-gray-400 normal-case">— backend output, streams while open (watch a crawl here)</span>'
        '</summary>'
        '<pre id="logtail" class="mt-2 bg-gray-900 text-green-300 text-xs rounded-lg p-3 h-56 overflow-auto whitespace-pre-wrap" '
        'style="font-family:var(--font-mono,monospace)">(open to start streaming…)</pre>'
        '</details>'
    )


def _health_strip(services: list[dict], documents, total: int, pending: int) -> str:
    pills = "".join(
        '<span class="inline-flex items-center gap-1.5 text-xs text-gray-600">'
        f'<span class="w-2 h-2 rounded-full {"bg-green-500" if s["ok"] else "bg-gray-300"}"></span>{_esc(s["label"])}</span>'
        for s in services
    )
    docs = documents if documents is not None else "—"
    return (
        '<div class="flex items-center gap-x-5 gap-y-2 flex-wrap mb-6 pb-4 border-b border-gray-200">'
        f'<div class="flex items-center gap-4 flex-wrap">{pills}</div>'
        '<span class="text-gray-300 hidden sm:inline">|</span>'
        f'<span class="text-xs text-gray-500">{docs} documents · {pending} pending · {total} queries</span>'
        '</div>'
    )


def _flow_strip() -> str:
    def lane(name: str, color: str, steps: list[str]) -> str:
        chips = '<span class="text-gray-300 px-1">→</span>'.join(
            f'<span class="px-2 py-0.5 rounded bg-{color}-50 text-{color}-700 text-xs font-mono whitespace-nowrap">{s}</span>'
            for s in steps
        )
        return (
            f'<div class="flex items-center gap-2 py-1">'
            f'<span class="w-16 shrink-0 text-xs font-semibold text-{color}-600 uppercase tracking-wide">{name}</span>'
            f'<div class="flex items-center flex-wrap gap-y-1">{chips}</div></div>'
        )
    return (
        '<div class="bg-white rounded-xl border border-gray-200 shadow-sm px-5 py-3 mb-4">'
        + lane("Query", "indigo", ["POST /invoke", "resolve_scope", "retrieve", "generate", "answer + log"])
        + lane("Ingest", "orange", ["POST /ingest/*", "extract / crawl", "chunk", "embed", "upsert"])
        + lane("Eval", "amber", ["scheduler (hourly)", "fetch pending", "LLM judge", "write score"])
        + '</div>'
    )


def _console_section() -> str:
    inp = "border border-gray-200 rounded-lg px-2.5 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-indigo-400"
    btn = "px-3 py-1.5 rounded-lg text-sm font-medium bg-indigo-600 text-white hover:bg-indigo-700 transition shrink-0"
    btn2 = "px-3 py-1.5 rounded-lg text-sm font-medium bg-white text-gray-700 border border-gray-200 hover:bg-gray-50 transition"
    grp = "text-[11px] font-semibold text-gray-400 uppercase tracking-wide mb-1.5"
    return f"""
    <div class="bg-white rounded-xl border border-gray-200 shadow-sm px-5 py-4">
      <div class="flex items-center justify-end mb-3">
        <input id="api-key" type="password" placeholder="X-API-Key (only if auth on)" class="{inp} w-52"/>
      </div>

      <p class="{grp}">Ask</p>
      <form onsubmit="return runQuery(event)" class="flex gap-2 mb-4">
        <input id="q-query" class="{inp} flex-1" placeholder="Ask a question…" required/>
        <input id="q-source" class="{inp} w-36" placeholder="source_id (optional)"/>
        <button class="{btn}">Query</button>
      </form>

      <p class="{grp}">Ingest</p>
      <div class="grid grid-cols-1 lg:grid-cols-3 gap-2 mb-4">
        <form onsubmit="return runFile(event)" class="flex gap-2 items-center">
          <input id="f-file" type="file" class="{inp} flex-1 file:mr-2 file:rounded file:border-0 file:bg-indigo-50 file:px-2 file:py-0.5 file:text-indigo-700"/>
          <button class="{btn}">Upload</button>
        </form>
        <form onsubmit="return runText(event)" class="flex gap-2">
          <input id="t-text" class="{inp} flex-1" placeholder="Paste text…" required/>
          <input id="t-name" class="{inp} w-28" placeholder="name"/>
          <button class="{btn}">Add</button>
        </form>
        <form onsubmit="return runWeb(event)" class="flex gap-2 items-center">
          <input id="w-url" class="{inp} flex-1" placeholder="https://site to crawl" required/>
          <input id="w-depth" type="number" min="0" class="{inp} w-16" placeholder="depth" title="crawl depth (blank → 2; clamped to ceiling)"/>
          <input id="w-pages" type="number" min="1" class="{inp} w-16" placeholder="pages" title="max pages (blank → 100; clamped to ceiling)"/>
          <label class="flex items-center gap-1 text-xs text-gray-600 whitespace-nowrap" title="map the section without embedding or storing"><input id="w-survey" type="checkbox"/> survey</label>
          <button class="{btn}">Crawl</button>
        </form>
      </div>

      <p class="{grp}">Evaluate &amp; data</p>
      <div class="flex gap-2 mb-4 flex-wrap">
        <button onclick="runPost('/eval-run')" class="{btn2}">Run eval pass</button>
        <button onclick="runPost('/eval-run?force=true')" class="{btn2}">Re-score all</button>
        <button onclick="runGet('/documents')" class="{btn2}">List documents</button>
        <button onclick="runGet('/eval-queue')" class="{btn2}">Eval queue</button>
        <button onclick="runGet('/eval-results?limit=5')" class="{btn2}">Recent results</button>
        <button onclick="runGet('/data/checkpoint')" class="{btn2}">Checkpoint</button>
      </div>

      <div class="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 mb-3">
        <p class="text-[11px] font-semibold text-red-700 uppercase tracking-wide mb-1.5">Danger zone — roll back</p>
        <div class="flex gap-2 flex-wrap items-center">
          <span class="text-xs text-red-700">delete data after:</span>
          <input id="purge-after" class="{inp} w-64" placeholder="ISO timestamp (from Checkpoint)"/>
          <button onclick="previewPurge()" class="{btn2}">Preview</button>
          <button onclick="doPurge()" class="px-3 py-1.5 rounded-lg text-sm font-medium bg-red-600 text-white hover:bg-red-700">Purge</button>
        </div>
      </div>

      <pre id="console-out" class="bg-gray-900 text-gray-100 text-xs rounded-lg p-3 overflow-auto max-h-72 whitespace-pre-wrap" style="font-family:var(--font-mono,monospace)">ready — pick an action above</pre>
    </div>
    <script>
      function _auth(extra) {{
        const k = document.getElementById('api-key').value.trim();
        const h = extra || {{}};
        if (k) h['X-API-Key'] = k;
        return h;
      }}
      function _show(x) {{
        const o = document.getElementById('console-out');
        o.textContent = (typeof x === 'string') ? x : JSON.stringify(x, null, 2);
      }}
      async function _go(p) {{
        _show('…');
        try {{
          const r = await p;
          const txt = await r.text();
          let body; try {{ body = JSON.parse(txt); }} catch {{ body = txt; }}
          _show(typeof body === 'string' ? (r.status + '  ' + body) : body);
        }} catch (e) {{ _show('error: ' + e.message); }}
      }}
      function _json(path, obj) {{
        return fetch(path, {{ method: 'POST', headers: _auth({{'Content-Type':'application/json'}}), body: JSON.stringify(obj) }});
      }}
      const _v = id => document.getElementById(id).value;
      function runQuery(e) {{ e.preventDefault();
        _go(_json('/invoke', {{ query: _v('q-query'), source_id: _v('q-source') }})); return false; }}
      function runWeb(e) {{ e.preventDefault();
        var body = {{ url: _v('w-url'), survey: document.getElementById('w-survey').checked }};
        var d = _v('w-depth'), p = _v('w-pages');
        if (d !== '') body.max_depth = parseInt(d, 10);
        if (p !== '') body.max_pages = parseInt(p, 10);
        _go(_json('/ingest/web', body)); return false; }}
      function runText(e) {{ e.preventDefault();
        _go(_json('/ingest/text', {{ text: _v('t-text'), source_name: _v('t-name') || 'pasted-text' }})); return false; }}
      function runFile(e) {{ e.preventDefault();
        const f = document.getElementById('f-file').files[0];
        if (!f) {{ _show('pick a file first'); return false; }}
        const fd = new FormData(); fd.append('file', f);
        _go(fetch('/ingest/file', {{ method: 'POST', headers: _auth(), body: fd }})); return false; }}
      function runGet(path) {{ _go(fetch(path, {{ headers: _auth() }})); }}
      function runPost(path) {{ _go(fetch(path, {{ method: 'POST', headers: _auth() }})); }}
      function previewPurge() {{
        var t = _v('purge-after');
        if (!t) {{ _show('enter a timestamp (click Checkpoint to get one)'); return; }}
        _go(_json('/data/purge-after', {{ after: t, dry_run: true }}));
      }}
      function doPurge() {{
        var t = _v('purge-after');
        if (!t) {{ _show('enter a timestamp (click Checkpoint to get one)'); return; }}
        if (!confirm('Permanently delete ALL data created after ' + t + '?\\nThis cannot be undone.')) return;
        _go(_json('/data/purge-after', {{ after: t, dry_run: false }}));
      }}
    </script>"""


def _endpoints_section(endpoints: list[dict]) -> str:
    if not endpoints:
        return ""
    method_color = {
        "GET":   "bg-blue-50 text-blue-700",
        "POST":  "bg-green-50 text-green-700",
        "PATCH": "bg-amber-50 text-amber-700",
        "PUT":   "bg-amber-50 text-amber-700",
        "DELETE": "bg-red-50 text-red-700",
    }
    cells = []
    for ep in endpoints:
        m = ep["method"]
        badge = method_color.get(m, "bg-gray-100 text-gray-600")
        cells.append(
            f'<div class="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-gray-100 bg-white">'
            f'<span class="px-1.5 py-0.5 rounded text-[10px] font-semibold {badge} w-14 text-center shrink-0">{_esc(m)}</span>'
            f'<span class="font-mono text-xs text-gray-700">{_esc(ep["path"])}</span>'
            f'<span class="text-xs text-gray-400 ml-auto">{_esc(ep.get("name",""))}</span>'
            f'</div>'
        )
    return (
        '<div class="bg-white rounded-xl border border-gray-200 shadow-sm px-5 py-4 mb-6">'
        '<p class="text-xs text-gray-500 uppercase tracking-wide mb-3">Endpoints</p>'
        f'<div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">{"".join(cells)}</div>'
        '</div>'
    )


def render_dashboard(rows: list[dict], verdict_filter: str = "", system: dict | None = None) -> str:
    total = len(rows)
    scored = [r for r in rows if r.get("eval_verdict") in ("PASS", "FAIL")]
    passed = sum(1 for r in scored if r.get("eval_verdict") == "PASS")
    failed = sum(1 for r in scored if r.get("eval_verdict") == "FAIL")
    pending = sum(1 for r in rows if not r.get("eval_verdict") or r.get("eval_verdict") == "")
    skipped = sum(1 for r in rows if r.get("eval_verdict") == "SKIP")
    scores = [r["eval_score"] for r in scored if r.get("eval_score") is not None]
    avg_score = sum(scores) / len(scores) if scores else None
    pass_rate = (passed / len(scored) * 100) if scored else None

    # ── per-metric averages (from the eval_metrics JSON column) ──────────────────
    _metric_keys = ("faithfulness", "relevance", "context", "attribution")
    _metric_vals: dict[str, list[float]] = {k: [] for k in _metric_keys}
    for r in rows:
        raw = r.get("eval_metrics")
        if not raw:
            continue
        try:
            md = json.loads(raw)
        except Exception:
            continue
        for k in _metric_keys:
            sc = md.get(k, {}).get("score")
            if sc is not None:
                _metric_vals[k].append(sc)
    metric_avgs = {k: (sum(v) / len(v) if v else None) for k, v in _metric_vals.items()}

    if not verdict_filter:
        display_rows = rows
    elif verdict_filter == "PENDING":
        display_rows = [r for r in rows if not (r.get("eval_verdict") or "")]
    else:
        display_rows = [r for r in rows if (r.get("eval_verdict") or "") == verdict_filter]

    rate_display = f"{pass_rate:.0f}%" if pass_rate is not None else "—"

    # ── metric-average panel ─────────────────────────────────────────────────────
    def metric_tile(label: str, key: str) -> str:
        avg = metric_avgs[key]
        n = len(_metric_vals[key])
        if avg is None:
            return (
                '<div class="bg-white rounded-xl border border-gray-200 shadow-sm px-4 py-3">'
                f'<p class="text-xs text-gray-500 uppercase tracking-wide">{label}</p>'
                '<p class="text-2xl font-bold text-gray-300 mt-1">—</p>'
                '<p class="text-xs text-gray-400 mt-0.5">no scored rows</p></div>'
            )
        color = "green" if avg >= 7 else ("yellow" if avg >= 4 else "red")
        pct = int(avg * 10)
        return (
            '<div class="bg-white rounded-xl border border-gray-200 shadow-sm px-4 py-3">'
            f'<p class="text-xs text-gray-500 uppercase tracking-wide">{label}</p>'
            f'<p class="text-2xl font-bold text-{color}-600 mt-1">{avg:.1f}<span class="text-sm text-gray-400 font-normal">/10</span></p>'
            f'<div class="w-full h-1.5 bg-gray-200 rounded-full overflow-hidden mt-1.5">'
            f'<div class="bg-{color}-500 h-full rounded-full" style="width:{pct}%"></div></div>'
            f'<p class="text-xs text-gray-400 mt-1">avg over {n} scored</p></div>'
        )

    metric_panel = (
        '<div class="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-6">'
        + metric_tile("Faithfulness", "faithfulness")
        + metric_tile("Relevance", "relevance")
        + metric_tile("Context", "context")
        + metric_tile("Attribution", "attribution")
        + '</div>'
    )

    rate_color = "green" if pass_rate and pass_rate >= 70 else ("red" if pass_rate is not None else "gray")
    quality_summary = (
        '<p class="text-xs text-gray-500 mb-3">'
        f'Pass rate <span class="font-semibold text-{rate_color}-600">{rate_display}</span> · '
        f'{len(scored)} scored · {pending} pending · {skipped} skipped</p>'
    )

    # ── filter bar ──────────────────────────────────────────────────────────────
    def filter_btn(label: str, value: str) -> str:
        active = verdict_filter == value
        cls = "bg-indigo-600 text-white" if active else "bg-white text-gray-600 hover:bg-gray-50 border border-gray-200"
        return f'<a href="?verdict={value}" class="px-3 py-1 rounded-lg text-sm font-medium {cls} transition">{label}</a>'

    filter_bar = (
        '<div class="flex gap-2 mb-4 flex-wrap">'
        + filter_btn("All", "")
        + filter_btn("PASS", "PASS")
        + filter_btn("FAIL", "FAIL")
        + filter_btn("Pending", "PENDING")
        + filter_btn("SKIP", "SKIP")
        + '</div>'
    )

    # ── table ───────────────────────────────────────────────────────────────────
    header = (
        '<thead><tr class="text-left text-xs text-gray-500 uppercase tracking-wide border-b border-gray-200">'
        + "".join(
            f'<th class="px-4 py-3 font-semibold">{h}</th>'
            for h in ["Query", "Answer", "Metrics", "Verdict", "Issues", "Run ID", "Queried", "Evaluated"]
        )
        + "</tr></thead>"
    )

    body_rows = []
    for r in display_rows:
        v = r.get("eval_verdict") or ""
        row_bg = (
            "bg-green-50 hover:bg-green-100"
            if v == "PASS"
            else ("bg-red-50 hover:bg-red-100" if v == "FAIL" else "hover:bg-gray-50")
        )
        queried_at = (r.get("queried_at") or "")[:19].replace("T", " ")
        eval_at = (r.get("eval_at") or "")[:19].replace("T", " ")

        golden_btn = (
            f'<button data-q="{_esc(r.get("query",""))}" data-sid="{_esc(r.get("source_id",""))}" '
            f'onclick="toGolden(this)" class="block text-xs text-indigo-600 hover:underline mt-1">→ golden</button>'
        )
        body_rows.append(
            f'<tr class="{row_bg} border-b border-gray-100 text-sm">'
            f'<td class="px-4 py-3 max-w-xs">{_truncate(r.get("query",""), 100)}</td>'
            f'<td class="px-4 py-3 max-w-xs text-gray-600">{_truncate(r.get("answer",""), 120)}</td>'
            f'<td class="px-4 py-3 whitespace-nowrap">{_metrics_cell(r.get("eval_metrics",""), r.get("eval_score"))}</td>'
            f'<td class="px-4 py-3 whitespace-nowrap">{_verdict_badge(v)}{golden_btn}</td>'
            f'<td class="px-4 py-3 max-w-xs">{_issues_cell(r.get("eval_metrics",""), r.get("eval_issues",""))}</td>'
            f'<td class="px-4 py-3 whitespace-nowrap">{_run_id_cell(r.get("run_id",""))}</td>'
            f'<td class="px-4 py-3 whitespace-nowrap text-xs text-gray-500">{_esc(queried_at)}</td>'
            f'<td class="px-4 py-3 whitespace-nowrap text-xs text-gray-500">{_esc(eval_at) or "<span class=text-gray-300>—</span>"}</td>'
            f"</tr>"
        )

    table_body = f"<tbody>{''.join(body_rows) if body_rows else '<tr><td colspan=8 class=px-4 py-12 text-center text-gray-400>No rows match this filter.</td></tr>'}</tbody>"

    table_html = (
        '<div class="overflow-x-auto rounded-xl border border-gray-200 shadow-sm bg-white">'
        f'<table class="min-w-full">{header}{table_body}</table>'
        '</div>'
    )

    row_count_note = (
        f'<p class="text-xs text-gray-400 mt-2">Showing {len(display_rows)} of {total} rows · '
        'metrics: <span class="font-mono">F</span> faithfulness · '
        '<span class="font-mono">R</span> relevance · '
        '<span class="font-mono">C</span> context · '
        '<span class="font-mono">A</span> attribution · '
        'auto-refreshes every 60 s while the console is idle</p>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>RAG Backend · Status</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/marked/12.0.0/marked.min.js"></script>
  {_DOC_STYLE}
</head>
<body class="bg-gray-50 min-h-screen">
  <div class="max-w-screen-2xl mx-auto px-6 py-8">

    <!-- Header -->
    <div class="flex items-center justify-between mb-4">
      <h1 class="text-2xl font-bold text-gray-900">RAG Backend · Status</h1>
      <a href="/dashboard" class="text-xs text-indigo-600 hover:underline">↺ Refresh now</a>
    </div>

    <!-- Compact health bar -->
    {_health_strip((system or {}).get("services", []), (system or {}).get("documents"), total, pending)}

    <!-- Live logs -->
    {_logs_panel()}

    <!-- Evaluation -->
    <details open class="mt-8">
      <summary class="cursor-pointer text-sm font-semibold text-gray-700 uppercase tracking-wide select-none">Evaluation</summary>
      <div class="mt-3">
        {quality_summary}
        {metric_panel}
      </div>
    </details>

    <!-- Console -->
    <details open class="mt-8">
      <summary class="cursor-pointer text-sm font-semibold text-gray-700 uppercase tracking-wide select-none">Console</summary>
      <div class="mt-3">
        {_console_section()}
      </div>
    </details>

    <!-- Query log -->
    <details open class="mt-8">
      <summary class="cursor-pointer text-sm font-semibold text-gray-700 uppercase tracking-wide select-none">Query log</summary>
      <div class="mt-3">
        {filter_bar}
        {table_html}
        {row_count_note}
      </div>
    </details>

    <!-- Docs (collapsible) -->
    {_docs_panel()}

    <!-- Reference (collapsible) -->
    <details class="mt-10">
      <summary class="cursor-pointer text-sm font-semibold text-gray-700 uppercase tracking-wide select-none">Reference — pipeline, services &amp; endpoints</summary>
      <div class="mt-4">
        {_flow_strip()}
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2 mb-4">{"".join(_service_card(s) for s in (system or {}).get("services", []))}</div>
        {_endpoints_section((system or {}).get("endpoints", []))}
      </div>
    </details>

  </div>
  <script>
    // Copy a golden-fixture stub for this row to the clipboard. The golden file
    // lives in the repo (tests/golden/product_specs.jsonl) — paste, fill in
    // expect_contains / expect_not_contains with the CORRECT answer, and commit.
    function toGolden(el) {{
      var line = JSON.stringify({{
        question: el.dataset.q,
        source_id: el.dataset.sid,
        expect_contains: [],
        expect_not_contains: []
      }});
      navigator.clipboard.writeText(line).then(function () {{
        var prev = el.textContent;
        el.textContent = 'copied — paste into product_specs.jsonl';
        setTimeout(function () {{ el.textContent = prev; }}, 1600);
      }});
    }}
    // Render a repo doc (markdown) into the Docs panel.
    async function loadDoc(name) {{
      var el = document.getElementById('doc-content');
      el.classList.remove('text-gray-400');
      el.textContent = 'loading…';
      try {{
        var r = await fetch('/doc/' + name);
        var d = await r.json();
        el.innerHTML = (window.marked ? marked.parse(d.markdown) : d.markdown);
      }} catch (e) {{ el.textContent = 'error: ' + e.message; }}
    }}

    // Live log tail — poll /logs only while the panel is open.
    var _logSeq = 0, _logTimer = null;
    async function _pollLogs() {{
      try {{
        var r = await fetch('/logs?after=' + _logSeq);
        var d = await r.json();
        _logSeq = d.seq;
        if (d.lines && d.lines.length) {{
          var el = document.getElementById('logtail');
          if (el.textContent.indexOf('(open') === 0) el.textContent = '';
          el.textContent += d.lines.join('\\n') + '\\n';
          el.scrollTop = el.scrollHeight;
        }}
      }} catch (e) {{}}
    }}
    (function () {{
      var d = document.getElementById('logs-details');
      if (!d) return;
      d.addEventListener('toggle', function () {{
        if (d.open) {{ _pollLogs(); _logTimer = setInterval(_pollLogs, 1500); }}
        else {{ clearInterval(_logTimer); _logTimer = null; }}
      }});
    }})();

    // Soft auto-refresh: only reload while the console output is untouched,
    // so an in-progress query/result is never wiped out.
    setInterval(function () {{
      var o = document.getElementById('console-out');
      if (o && o.textContent.indexOf('ready —') === 0) location.reload();
    }}, 60000);
  </script>
</body>
</html>"""
