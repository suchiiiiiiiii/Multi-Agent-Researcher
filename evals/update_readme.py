"""Fill the README evaluation table from the latest nexus and baseline summaries.

    python -m evals.update_readme
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "results"


def latest(mode: str) -> dict:
    files = sorted(RESULTS.glob(f"{mode}-*-summary.json"))
    if not files:
        raise SystemExit(f"No {mode} results yet: run python -m evals.run_eval --mode {mode}")
    return json.loads(files[-1].read_text())


def fmt(v, pct=False):
    if v is None:
        return "-"
    return f"{v * 100:.0f}%" if pct else (f"{v:,.0f}" if v >= 100 else f"{v:g}")


def main() -> None:
    n, b = latest("nexus"), latest("baseline")
    rows = [
        ("Citation precision (supported / cited claims, before removal)", "citation_precision", True),
        ("Citation coverage (cited / substantive sentences)", "citation_coverage", True),
        ("Sources cited", "sources_cited", False),
        ("Critic score (LLM judge, /10)", "critic_score", False),
        ("Latency (s)", "latency_s", False),
        ("Tokens per report", "tokens", False),
    ]
    table = "| Metric | Nexus | Single-agent baseline |\n| --- | --- | --- |\n" + "\n".join(
        f"| {label} | {fmt(n.get(k), pct)} | {fmt(b.get(k), pct)} |" for label, k, pct in rows)
    table += f"\n\n_{n['n']} topics per system; errors: Nexus {n['errors']}, baseline {b['errors']}._"
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    new = re.sub(r"\| Metric \| Nexus \| Single-agent baseline \|.*?(?=\n\n[A-Z])", table, text, count=1, flags=re.S)
    readme.write_text(new, encoding="utf-8")
    print(table)


if __name__ == "__main__":
    main()
