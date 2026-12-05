"""CLI: python -m nexus "your research topic" """
import json
import sys

from dotenv import load_dotenv

load_dotenv()

from nexus.graph import run  # noqa: E402

if __name__ == "__main__":
    topic = " ".join(sys.argv[1:]) or input("Research topic: ")
    out = run(topic)
    print(out["final_report"])
    print("\n" + json.dumps(out["metrics"], indent=2))
