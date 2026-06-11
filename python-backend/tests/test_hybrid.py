from types import SimpleNamespace

from app.core import tools


def test_keywords_drops_stopwords_and_short_tokens():
    assert tools._keywords("What is a SCADA system?") == ["scada", "system"]
    assert tools._keywords("How do I use it?") == []  # all stopwords/short


def _p(pid, text):
    return SimpleNamespace(id=pid, payload={"chunk_text": text}, score=0.0)


def test_keyword_rank_favors_rare_term():
    # "system" is common (appears everywhere → low IDF); "scada" is rare → high IDF.
    pts = [
        _p("dcs", "distributed control system for operations"),
        _p("deltav", "deltav automation system"),
        _p("scada", "a SCADA system for remote monitoring"),
        _p("ovation", "ovation power system"),
    ]
    ranked = tools._keyword_rank(pts, ["scada", "system"])
    assert ranked[0].id == "scada"  # only one with the rare discriminating term


def test_rrf_lifts_doc_strong_in_keyword_leg():
    dense = [_p("dcs", ""), _p("deltav", ""), _p("oil", ""), _p("scada", ""), _p("ov", "")]
    kw = [_p("scada", "")]  # keyword leg ranks scada #1
    fused = tools._rrf([dense, kw])
    # scada (dense #4 + keyword #1) should beat oil (dense #3, absent from keyword)
    ids = [p.id for p in fused]
    assert ids.index("scada") < ids.index("oil")
