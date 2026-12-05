"""LangGraph orchestrator-worker research agent.

plan -> (Send) research x N in parallel -> synthesize -> verify -> critique
critique -> (Send) research on gaps -> synthesize ...   (at most max_iterations rounds)
critique -> finalize
"""
from __future__ import annotations

import operator
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from nexus import prompts
from nexus.citations import (
    CITE_RE,
    best_passages,
    citation_coverage,
    normalize_citations,
    normalize_url,
    cited_ids,
    extract_cited_claims,
    rank_results,
    register_sources,
    remove_sentences,
    strip_unknown_citations,
)
import logging

from nexus.deps import Deps, is_rate_limit
from nexus.schemas import Critique, Findings, Plan, Verification


log = logging.getLogger("nexus.graph")


class ResearchState(TypedDict, total=False):
    topic: str
    sub_questions: list[dict]
    raw_sources: Annotated[list[dict], operator.add]
    raw_findings: Annotated[list[dict], operator.add]
    sources: list[dict]
    report: str
    verification: dict
    critique: dict
    iteration: int
    final_report: str
    metrics: dict


class ResearchTask(TypedDict):
    topic: str
    sub_question: dict


def _deps(config: RunnableConfig) -> Deps:
    return config["configurable"]["deps"]


# ---- nodes -----------------------------------------------------------------

def plan(state: ResearchState, config: RunnableConfig) -> dict:
    deps = _deps(config)
    n = deps.settings.max_sub_questions
    try:
        result: Plan = deps.structured(
            Plan, prompts.PLANNER.format(n=n, topic=state["topic"], today=date.today().isoformat()))
        qs = [q.model_dump() for q in result.sub_questions[:n]]
    except Exception as exc:
        if is_rate_limit(exc):
            raise
        log.warning("planner failed, researching the topic directly: %s", exc)
        qs = []
    qs = qs or [{"question": state["topic"], "angle": "web"}]
    return {"sub_questions": qs, "iteration": 0}


def fan_out(state: ResearchState) -> list[Send]:
    return [Send("research", {"topic": state["topic"], "sub_question": q}) for q in state["sub_questions"]]


def research(task: ResearchTask, config: RunnableConfig) -> dict:
    """One researcher: search, scrape the best pages, extract cited findings."""
    deps, s = _deps(config), _deps(config).settings
    q = task["sub_question"]
    try:
        hits = rank_results(deps.search(q["question"], q.get("angle", "web"), s.results_per_query))
    except Exception:
        hits = []
    hits = hits[: s.pages_per_question]
    if not hits:
        return {"raw_sources": [], "raw_findings": []}

    with ThreadPoolExecutor(max_workers=len(hits)) as pool:
        pages = list(pool.map(deps.scrape, [h["url"] for h in hits]))
    sources = [
        {"url": h["url"], "title": h["title"] or h["url"], "content": page or h.get("snippet", ""),
         "question": q["question"], "angle": q.get("angle", "web")}
        for h, page in zip(hits, pages)
    ]
    listing = "\n\n".join(f"[{i}] {src['title']} ({src['url']})\n{src['content'][: s.scrape_chars]}"
                          for i, src in enumerate(sources, 1))
    try:
        result: Findings = deps.structured(
            Findings, prompts.RESEARCHER.format(topic=task["topic"], question=q["question"], sources=listing))
    except Exception as exc:
        if is_rate_limit(exc):
            raise
        log.warning("researcher failed to extract findings for %r: %s", q["question"], exc)
        result = Findings()
    findings = [
        {"claim": f.claim, "url": sources[f.source_index - 1]["url"], "question": q["question"]}
        for f in result.findings
        if 1 <= f.source_index <= len(sources)
    ]
    return {"raw_sources": sources, "raw_findings": findings}


def synthesize(state: ResearchState, config: RunnableConfig) -> dict:
    deps = _deps(config)
    sources = register_sources(state.get("raw_sources", []))
    id_for = {normalize_url(src["url"]): src["id"] for src in sources}
    lines = []
    for f in state.get("raw_findings", []):
        sid = id_for.get(normalize_url(f["url"]))
        if sid:
            lines.append(f"- {f['claim']} [{sid}]")
    if not lines:
        return {"sources": sources, "report": "## Introduction\n\nNo reliable sources were found for this topic."}
    questions = "\n".join(f"- {q['question']}" for q in state["sub_questions"])
    report = deps.text(prompts.WRITER.format(topic=state["topic"], questions=questions,
                                             findings="\n".join(lines)), writer=True)
    report = strip_unknown_citations(normalize_citations(report), {src["id"] for src in sources})
    return {"sources": sources, "report": report}


def verify(state: ResearchState, config: RunnableConfig) -> dict:
    """Check every cited sentence against its source text; remove unsupported ones."""
    deps, s = _deps(config), _deps(config).settings
    claims = extract_cited_claims(state["report"])
    if not claims:
        return {"verification": {"checked": 0, "supported": 0, "removed": []}}
    src_by_id = {src["id"]: src for src in state["sources"]}

    def block(c: dict) -> str:
        # Per-claim evidence: the most relevant passages of each cited source, from anywhere in the page.
        evidence = "\n".join(
            f"   [{sid}] {src_by_id[sid]['title']}: "
            f"{best_passages(src_by_id[sid]['content'], c['text'], k=2, window=s.excerpt_chars // 3)}"
            for sid in c["sources"] if sid in src_by_id)
        return f"{c['id']}. {c['text']}\n{evidence or '   (no source text available)'}"

    def check(batch: list[dict]) -> list | None:
        try:
            result: Verification = deps.structured(
                Verification, prompts.VERIFIER.format(topic=state["topic"], claims="\n\n".join(map(block, batch))))
            return result.verdicts
        except Exception as exc:
            if is_rate_limit(exc):
                raise
            log.warning("verifier batch failed; keeping %d claims unchecked: %s", len(batch), exc)
            return None

    # Small batches keep each answer short (no truncated JSON) and run in parallel.
    size = s.verify_batch
    batches = [claims[i:i + size] for i in range(0, len(claims), size)]
    with ThreadPoolExecutor(max_workers=min(3, len(batches))) as pool:
        outcomes = list(pool.map(check, batches))

    verdicts, unchecked_ids = {}, set()
    for batch, result in zip(batches, outcomes):
        ids = {c["id"] for c in batch}
        if result is None:
            unchecked_ids |= ids
        else:
            verdicts.update({v.claim_id: v for v in result if v.claim_id in ids})
    unsupported_ids = {i for i, v in verdicts.items() if not v.supported}
    off_topic_ids = {i for i, v in verdicts.items() if v.supported and not v.on_topic}
    removed = [c["text"] for c in claims if c["id"] in unsupported_ids | off_topic_ids]
    checked = len(claims) - len(unchecked_ids)
    return {
        "report": remove_sentences(state["report"], set(removed)),
        "verification": {"checked": checked, "supported": checked - len(unsupported_ids),
                         "unsupported": len(unsupported_ids), "off_topic": len(off_topic_ids),
                         "unchecked": len(unchecked_ids), "removed": removed},
    }


def critique(state: ResearchState, config: RunnableConfig) -> dict:
    deps, s = _deps(config), _deps(config).settings
    try:
        result: Critique = deps.structured(
            Critique, prompts.CRITIC.format(topic=state["topic"], report=state["report"], k=s.max_followups))
    except Exception as exc:
        if is_rate_limit(exc):
            raise
        log.warning("critic failed; accepting the report without review: %s", exc)
        return {"critique": {"score": None, "strengths": [], "weaknesses": ["Automatic review was unavailable for this run."],
                             "off_topic_sections": [], "weak_evidence": [], "follow_up_questions": [],
                             "will_research_more": False}}
    result.score = max(1, min(10, result.score))
    crit = result.model_dump()
    # Loop on a low score OR on concrete, listed problems: a lenient score alone cannot wave them through.
    has_problems = bool(result.off_topic_sections or result.weak_evidence)
    loop = ((result.score < s.critic_threshold or has_problems) and bool(result.follow_up_questions)
            and state.get("iteration", 0) < s.max_iterations)
    crit["will_research_more"] = loop
    update: dict = {"critique": crit, "iteration": state.get("iteration", 0) + (1 if loop else 0)}
    if loop:
        follow = [{"question": q, "angle": "web"} for q in result.follow_up_questions[: s.max_followups]]
        update["sub_questions"] = state["sub_questions"] + follow
    return update


def after_critique(state: ResearchState) -> list[Send] | str:
    crit = state.get("critique", {})
    if not crit.get("will_research_more"):
        return "finalize"
    n = len(crit.get("follow_up_questions", []))
    new_qs = state["sub_questions"][-n:] if n else []
    return [Send("research", {"topic": state["topic"], "sub_question": q}) for q in new_qs] or "finalize"


def renumber_citations(report: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Renumber cited sources S1..Sn in order of first citation; drop uncited ones."""
    by_id = {src["id"]: src for src in sources}
    order = [sid for sid in cited_ids(report) if sid in by_id]
    mapping = {old: f"S{i}" for i, old in enumerate(order, 1)}
    report = CITE_RE.sub(lambda m: f"[{mapping[m.group(1)]}]" if m.group(1) in mapping else "", report)
    return report, [{**by_id[old], "id": mapping[old]} for old in order]


def renumber_mentions(text: str, mapping: dict[str, str]) -> str:
    """Rewrite S# mentions in free text (e.g. the critic's notes) to the final numbering."""
    return re.sub(r"\bS(\d+)\b", lambda m: f"source {mapping[m.group(0)][1:]}" if m.group(0) in mapping
                  else "an uncited source", text)


def finalize(state: ResearchState) -> dict:
    report, cited = renumber_citations(state["report"], state.get("sources", []))
    by_id = {src["id"]: src for src in state.get("sources", [])}
    mapping = {old: f"S{i}" for i, old in enumerate([x for x in cited_ids(state["report"]) if x in by_id], 1)}
    crit = dict(state.get("critique") or {})
    for key in ("strengths", "weaknesses", "weak_evidence", "off_topic_sections"):
        if crit.get(key):
            crit[key] = [renumber_mentions(x, mapping) for x in crit[key]]
    refs = "\n".join(f"[{src['id']}] {src['title']} - {src['url']}" for src in cited)
    ver = state.get("verification", {})
    metrics = {
        "sub_questions": len(state.get("sub_questions", [])),
        "sources_found": len(state.get("sources", [])),
        "sources_cited": len(cited),
        "claims_checked": ver.get("checked", 0),
        "claims_supported": ver.get("supported", 0),
        "claims_removed": len(ver.get("removed", [])),
        "claims_off_topic": ver.get("off_topic", 0),
        "claims_unchecked": ver.get("unchecked", 0),
        "citation_coverage": citation_coverage(report),
        "critic_score": state.get("critique", {}).get("score"),
        "research_rounds": 1 + state.get("iteration", 0),
    }
    final = f"{report}\n\n## Sources\n\n{refs}" if refs else report
    return {"final_report": final, "metrics": metrics, "critique": crit}


def build_graph():
    g = StateGraph(ResearchState)
    g.add_node("plan", plan)
    g.add_node("research", research)
    g.add_node("synthesize", synthesize)
    g.add_node("verify", verify)
    g.add_node("critique", critique)
    g.add_node("finalize", finalize)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", fan_out, ["research"])
    g.add_edge("research", "synthesize")
    g.add_edge("synthesize", "verify")
    g.add_edge("verify", "critique")
    g.add_conditional_edges("critique", after_critique, ["research", "finalize"])
    g.add_edge("finalize", END)
    return g.compile()


graph = build_graph()


def run(topic: str, deps: Deps | None = None, callbacks: list | None = None) -> dict:
    config = {"configurable": {"deps": deps or Deps()}, "callbacks": callbacks or [], "recursion_limit": 50}
    return graph.invoke({"topic": topic}, config)
