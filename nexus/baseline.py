"""Single-agent baseline for evals: one search, read top pages, write a cited report.

Scored with the same verifier and critic as the multi-agent graph so numbers compare.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from nexus import prompts
from nexus.citations import citation_coverage, cited_ids, normalize_citations, rank_results, strip_unknown_citations
from nexus.deps import Deps
from nexus.graph import critique, verify

BASELINE_WRITER = """Write a research report on: {topic}
Use ONLY the sources below. End every factual sentence with its citation before the full stop, e.g. [S2].
Structure: ## Introduction, ## Key Findings (with ### subsections), ## Conclusion. No Sources section.

Sources:
{sources}"""


def run_baseline(topic: str, deps: Deps | None = None, callbacks: list | None = None) -> dict:
    deps = deps or Deps()
    deps.callbacks = callbacks or []
    s = deps.settings
    hits = rank_results(deps.search(topic, "web", s.results_per_query))[: s.pages_per_question + 2]
    with ThreadPoolExecutor(max_workers=max(1, len(hits))) as pool:
        pages = list(pool.map(deps.scrape, [h["url"] for h in hits]))
    sources = [{"id": f"S{i}", "url": h["url"], "title": h["title"] or h["url"], "content": p or h.get("snippet", "")}
               for i, (h, p) in enumerate(zip(hits, pages), 1)]
    listing = "\n\n".join(f"[{x['id']}] {x['title']}\n{x['content'][: s.scrape_chars]}" for x in sources)
    report = deps.text(BASELINE_WRITER.format(topic=topic, sources=listing), writer=True)
    report = strip_unknown_citations(normalize_citations(report), {x["id"] for x in sources})
    config = {"configurable": {"deps": deps}}
    state = {"topic": topic, "report": report, "sources": sources, "sub_questions": [], "iteration": s.max_iterations}
    ver = verify(state, config)["verification"]
    crit = critique(state, config)["critique"]
    return {
        "final_report": report,
        "verification": ver,
        "critique": crit,
        "metrics": {
            "sources_found": len(sources),
            "sources_cited": len(cited_ids(report)),
            "claims_checked": ver["checked"],
            "claims_supported": ver["supported"],
            "citation_coverage": citation_coverage(report),
            "critic_score": crit["score"],
        },
    }


__all__ = ["run_baseline", "prompts"]
