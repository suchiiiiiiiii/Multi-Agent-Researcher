"""CLI: python -m nexus "your research topic"

Prints each agent step as it finishes, then the report and run metrics.
"""
import json
import sys
import time

from dotenv import load_dotenv

load_dotenv()

from nexus.deps import Deps  # noqa: E402
from nexus.graph import graph  # noqa: E402


def main() -> None:
    topic = " ".join(sys.argv[1:]).strip() or input("Research topic: ").strip()
    print(f"Researching: {topic}\n", flush=True)
    config = {"configurable": {"deps": Deps()}, "recursion_limit": 50}
    t0, final = time.perf_counter(), {}
    for chunk in graph.stream({"topic": topic}, config, stream_mode="updates"):
        for node, update in chunk.items():
            update = update or {}
            elapsed = f"[{time.perf_counter() - t0:5.1f}s]"
            if node == "plan":
                print(f"{elapsed} Planner: {len(update['sub_questions'])} sub-questions")
                for q in update["sub_questions"]:
                    print(f"          - ({q['angle']}) {q['question']}")
            elif node == "research":
                srcs = update.get("raw_sources", [])
                q = srcs[0]["question"] if srcs else "(no results)"
                print(f"{elapsed} Researcher done: {q} -> {len(srcs)} sources, "
                      f"{len(update.get('raw_findings', []))} findings")
            elif node == "synthesize":
                print(f"{elapsed} Writer: draft from {len(update.get('sources', []))} sources")
            elif node == "verify":
                v = update.get("verification", {})
                print(f"{elapsed} Verifier: {v.get('supported', 0)}/{v.get('checked', 0)} cited claims supported, "
                      f"{v.get('off_topic', 0)} off-topic, {len(v.get('removed', []))} removed"
                      + (f", {v['unchecked']} could not be checked" if v.get("unchecked") else ""))
            elif node == "critique":
                c = update["critique"]
                more = "requesting more research" if c.get("will_research_more") else "accepted"
                print(f"{elapsed} Critic: " + (f"{c['score']}/10, {more}" if c.get("score") is not None else "review unavailable"))
                for issue in c.get("off_topic_sections", []) + c.get("weak_evidence", []):
                    print(f"          ! {issue}")
            elif node == "finalize":
                final = update
            sys.stdout.flush()
    print("\n" + "=" * 70 + "\n")
    print(final.get("final_report", "(no report)"))
    print("\n" + json.dumps(final.get("metrics", {}), indent=2))


if __name__ == "__main__":
    main()
