from nexus.citations import (
    citation_coverage,
    cited_ids,
    extract_cited_claims,
    normalize_url,
    rank_results,
    register_sources,
    remove_sentences,
    strip_unknown_citations,
)

REPORT = """## Key Findings

Sales rose 12% in 2025 [S1]. Analysts expect slower growth [S2]. This sentence has no citation at all here.
- Prices fell [S1][S3].
"""


def test_normalize_url():
    assert normalize_url("https://WWW.Example.com/a/#x") == "https://example.com/a"


def test_register_dedupes_and_numbers():
    srcs = register_sources([
        {"url": "https://a.com/x", "content": "short"},
        {"url": "https://www.a.com/x/", "content": "much longer content"},
        {"url": "https://b.com", "content": "b"},
    ])
    assert [s["id"] for s in srcs] == ["S1", "S2"]
    assert srcs[0]["content"] == "much longer content"


def test_rank_drops_video_and_prefers_credible():
    ranked = rank_results([
        {"url": "https://youtube.com/watch?v=1", "snippet": "x" * 500},
        {"url": "https://blog.example.com", "snippet": "x" * 100},
        {"url": "https://www.reuters.com/a", "snippet": "x" * 100},
    ])
    assert [r["url"] for r in ranked] == ["https://www.reuters.com/a", "https://blog.example.com"]


def test_extract_claims():
    claims = extract_cited_claims(REPORT)
    assert [c["text"] for c in claims] == [
        "Sales rose 12% in 2025 [S1].", "Analysts expect slower growth [S2].", "Prices fell [S1][S3]."]
    assert claims[2]["sources"] == ["S1", "S3"]


def test_remove_sentences_keeps_rest_and_drops_empty_items():
    out = remove_sentences(REPORT, {"Analysts expect slower growth [S2].", "Prices fell [S1][S3]."})
    assert "Analysts" not in out and "Prices" not in out
    assert "Sales rose 12% in 2025 [S1]." in out and "## Key Findings" in out


def test_unknown_citations_and_coverage():
    assert strip_unknown_citations("A [S1] B [S9].", {"S1"}) == "A [S1] B ."
    assert citation_coverage(REPORT, min_chars=20) == 0.75
    assert cited_ids(REPORT) == ["S1", "S2", "S3"]


def test_finalize_renumbers_cited_sources_from_s1():
    from nexus.graph import renumber_citations

    sources = [{"id": f"S{i}", "url": f"https://x.com/{i}", "title": f"T{i}"} for i in range(1, 6)]
    report, cited = renumber_citations("A [S3]. B [S5][S3]. C [S9].", sources)
    assert report == "A [S1]. B [S2][S1]. C ."
    assert [(c["id"], c["title"]) for c in cited] == [("S1", "T3"), ("S2", "T5")]


def test_rank_demotes_market_report_sites():
    ranked = rank_results([
        {"url": "https://dataintelo.com/report/x", "snippet": "x" * 600},
        {"url": "https://www.nature.com/articles/y", "snippet": "x" * 100},
        {"url": "https://example.org/z", "snippet": "x" * 300},
    ])
    assert ranked[-1]["url"].startswith("https://dataintelo")


def test_grouped_citations_are_split():
    from nexus.citations import normalize_citations

    assert normalize_citations("A [S3, S6]. B [S1;S2]. C [S4].") == "A [S3][S6]. B [S1][S2]. C [S4]."
    assert cited_ids(normalize_citations("X [S2, S9].")) == ["S2", "S9"]


def test_arxiv_versions_dedupe():
    urls = ["https://arxiv.org/pdf/2312.10997.pdf", "https://arxiv.org/pdf/2312.10997", "https://arxiv.org/abs/2312.10997v5"]
    assert {normalize_url(u) for u in urls} == {"https://arxiv.org/abs/2312.10997"}
    srcs = register_sources([{"url": u, "content": "x"} for u in urls])
    assert len(srcs) == 1


def test_best_passages_finds_evidence_deep_in_the_page():
    from nexus.citations import best_passages

    filler = "Unrelated introduction text about the company history and its offices. " * 60
    page = filler + "Toyota plans to launch all-solid-state batteries in 2027 for its first EVs. " + filler
    out = best_passages(page, "Toyota targets 2027 for solid-state batteries", k=1, window=300)
    assert "2027" in out and "Toyota" in out
    assert len(out) <= 300


def test_critic_mentions_follow_final_numbering():
    from nexus.graph import finalize

    state = {"report": "A [S2]. B [S9].", "sources": [{"id": f"S{i}", "url": f"https://x.com/{i}", "title": f"T{i}"} for i in range(1, 12)],
             "critique": {"score": 7, "weaknesses": ["Relies heavily on S2.", "Cites S9 and S11 only."]}, "sub_questions": []}
    out = finalize(state)
    assert out["critique"]["weaknesses"] == ["Relies heavily on source 1.", "Cites source 2 and an uncited source only."]
    assert "[S1]" in out["final_report"] and "[S2]" in out["final_report"]
