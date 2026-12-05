# Nexus: Deep Research Agent

Nexus turns a topic into a cited research report. A **LangGraph** orchestrator plans sub-questions, runs **researcher agents in parallel**, writes a report where every factual sentence cites a source, **checks each cited sentence against the source text**, and lets a **critic** send gaps back for another research round.

![CI](https://github.com/suchiiiiiiiii/Multi-Agent-Researcher/actions/workflows/ci.yml/badge.svg)

## Architecture

```mermaid
flowchart LR
    T[Topic] --> P[Planner<br/>sub-questions + angle]
    P -->|Send, in parallel| R1[News researcher]
    P --> R2[Academic researcher]
    P --> R3[Web researcher]
    R1 & R2 & R3 --> S[Synthesizer<br/>source registry, cited draft]
    S --> V[Citation verifier<br/>claims vs source text]
    V --> C[Critic]
    C -->|score below threshold:<br/>research the gaps, max 2 rounds| R3
    C -->|accepted| F[Report + sources + metrics]
```

| Node | What it does |
| --- | --- |
| `plan` | Structured output: up to 4 sub-questions, each tagged `news`, `academic` or `web` |
| `research` (x N, via `Send`) | Tavily search routed by angle (news topic, academic domains, web), ranks results, reads the top pages concurrently, extracts findings that cite a numbered source |
| `synthesize` | Deduplicates sources into a registry (`S1..Sn`), writes the report; citations to unknown ids are stripped |
| `verify` | One LLM fact-check pass over every cited sentence against its source excerpts; unsupported sentences are removed |
| `critique` | Scores 1-10; below the threshold, its follow-up questions fan out to new researchers |
| `finalize` | Appends the sources actually cited and computes run metrics |

Every run reports: sources found and cited, claims checked / supported / removed, citation coverage, critic score, research rounds, seconds and tokens.

## Evaluation

`evals/` holds 20 starter topics (technical, policy, contested, recent) and a harness that runs Nexus or a **single-agent baseline** (one search, read, write) through the same verifier and critic:

```bash
python -m evals.run_eval --mode nexus --limit 20
python -m evals.run_eval --mode baseline --limit 20
```

| Metric | Nexus | Single-agent baseline |
| --- | --- | --- |
| Citation precision (supported / cited claims, before removal) | _run evals_ | _run evals_ |
| Citation coverage (cited / substantive sentences) | | |
| Sources cited | | |
| Critic score (LLM judge, /10) | | |
| Latency (s) / tokens | | |

The critic is an LLM judge. Before trusting small differences, label ~50 reports yourself and check agreement. The `eval` GitHub workflow runs a small live eval and fails a PR if mean citation precision drops below 0.85.

## Run it

```bash
cp .env.example .env            # TAVILY_API_KEY + one LLM key (Gemini, Groq, Mistral) or Ollama
pip install -r requirements-dev.txt
uvicorn app:app --reload        # http://localhost:8000
python -m nexus "state of solid-state batteries"   # CLI
pytest -q                       # offline tests with a fake LLM and search
```

Deploy for free on **Vercel Hobby**: `vercel.json` sets the function limit to 300 s (a run takes 1-2.5 min) and the
progress stream sends keep-alives. Add `TAVILY_API_KEY`, `GROQ_API_KEY` and `LLM_PROVIDER=groq` as environment
variables in the Vercel project. The `Dockerfile` also runs on any container host.

## Design decisions

- **Orchestrator-worker, not a chain.** Each researcher has its own context window, so breadth does not crowd out depth.
- **Verify, then critique.** The verifier handles grounding; the critic only judges coverage and depth, so neither job dilutes the other.
- **Bounded loops.** Follow-up rounds, sub-questions and pages per question are capped (`NEXUS_*` env vars) to keep cost predictable.
- **Provider-agnostic.** `LLM_PROVIDER` switches between Gemini, Groq, Mistral and local Ollama; on Groq, a small model handles the many worker calls and a larger one writes the report.
- **Testable by design.** Nodes talk to a small `Deps` interface (LLM, search, scrape), so the whole graph runs offline in tests.

## Roadmap

- Human approval of the plan (LangGraph `interrupt`)
- Langfuse tracing and per-run cost
- Expose `research(topic)` as an MCP server
- Persistent runs with a checkpointer
