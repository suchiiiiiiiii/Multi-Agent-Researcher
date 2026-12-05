"""Run Nexus (or the single-agent baseline) over the question set and report metrics.

    python -m evals.run_eval --mode nexus --limit 5
    python -m evals.run_eval --mode baseline --limit 5
    python -m evals.run_eval --mode nexus --limit 3 --min-precision 0.85   # CI gate

Metrics per question: citation precision (verified-supported / cited claims, measured
before unsupported claims are removed), citation coverage, sources cited, critic score,
latency and tokens. The critic is an LLM judge: calibrate it against your own labels
before trusting small differences.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.callbacks import UsageMetadataCallbackHandler

load_dotenv()

from nexus.baseline import run_baseline  # noqa: E402
from nexus.deps import Deps  # noqa: E402
from nexus.graph import run  # noqa: E402

ROOT = Path(__file__).parent


def total_tokens(usage: dict) -> int:
    return sum(u.get("total_tokens", 0) for u in usage.values())


def evaluate(mode: str, limit: int) -> list[dict]:
    questions = [json.loads(line) for line in (ROOT / "questions.jsonl").read_text().splitlines() if line.strip()]
    rows = []
    for q in questions[:limit]:
        usage = UsageMetadataCallbackHandler()
        deps = Deps()
        t0 = time.perf_counter()
        try:
            if mode == "nexus":
                out = run(q["topic"], deps=deps, callbacks=[usage])
            else:
                out = run_baseline(q["topic"], deps=deps, callbacks=[usage])
            error = None
        except Exception as exc:  # record and continue
            out, error = {"metrics": {}}, str(exc)
        m = out.get("metrics", {})
        checked = m.get("claims_checked", 0)
        rows.append({
            "id": q["id"], "type": q["type"], "mode": mode, "error": error,
            "citation_precision": round(m.get("claims_supported", 0) / checked, 3) if checked else None,
            "citation_coverage": m.get("citation_coverage"),
            "sources_cited": m.get("sources_cited"),
            "critic_score": m.get("critic_score"),
            "latency_s": round(time.perf_counter() - t0, 1),
            "tokens": total_tokens(usage.usage_metadata) or None,
        })
        print(json.dumps(rows[-1]), flush=True)
    return rows


def summarize(rows: list[dict]) -> dict:
    def mean(key):
        vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
        return round(statistics.mean(vals), 3) if vals else None

    return {k: mean(k) for k in ("citation_precision", "citation_coverage", "sources_cited",
                                 "critic_score", "latency_s", "tokens")} | {
        "n": len(rows), "errors": sum(1 for r in rows if r["error"])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["nexus", "baseline"], default="nexus")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--min-precision", type=float, default=None, help="fail if mean precision is below this")
    args = ap.parse_args()

    rows = evaluate(args.mode, args.limit)
    summary = summarize(rows)
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    (out_dir / f"{args.mode}-{stamp}.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    (out_dir / f"{args.mode}-{stamp}-summary.json").write_text(json.dumps(summary, indent=2))
    print("\nSUMMARY", json.dumps(summary, indent=2))

    if args.min_precision is not None and (summary["citation_precision"] or 0) < args.min_precision:
        print(f"FAIL: citation precision {summary['citation_precision']} < {args.min_precision}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
