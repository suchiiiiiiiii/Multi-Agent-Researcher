"""End-to-end graph run with fake LLM, search and scraping (no network)."""
import re

from nexus.config import Settings
from nexus.graph import run
from nexus.schemas import Critique, Finding, Findings, Plan, SubQuestion, Verdict, Verification


class FakeDeps:
    def __init__(self):
        self.settings = Settings()
        self.critic_calls = 0
        self.searches = []

    def structured(self, schema, prompt, writer=False):
        if schema is Plan:
            return Plan(sub_questions=[SubQuestion(question="market size", angle="news"),
                                       SubQuestion(question="key players", angle="web")])
        if schema is Findings:
            q = re.search(r"Sub-question: (.+)", prompt).group(1)
            return Findings(findings=[Finding(claim=f"Fact one about {q} is stated", source_index=1),
                                      Finding(claim=f"Fact two about {q} is stated", source_index=2),
                                      Finding(claim="Bad index", source_index=9)])
        if schema is Verification:
            n = len(re.findall(r"^\d+\. ", prompt, flags=re.M))
            return Verification(verdicts=[Verdict(claim_id=i, supported=(i != 2)) for i in range(1, n + 1)])
        if schema is Critique:
            self.critic_calls += 1
            if self.critic_calls == 1:
                return Critique(score=5, weaknesses=["thin"], follow_up_questions=["pricing trends"])
            return Critique(score=8, strengths=["good"])
        raise AssertionError(schema)

    def text(self, prompt, writer=False):
        lines = re.findall(r"^- (.+) \[(S\d+)\]$", prompt, flags=re.M)
        body = "\n".join(f"- {claim} [{sid}]." for claim, sid in lines)
        return f"## Introduction\n\nThis report covers the topic in detail [S1].\n\n## Key Findings\n\n{body}\n\n## Conclusion\n\nDone."

    def search(self, query, angle, k):
        self.searches.append((query, angle))
        slug = query.replace(" ", "-")
        return [{"title": f"{query} A", "url": f"https://a.com/{slug}", "snippet": "a" * 300},
                {"title": f"{query} B", "url": f"https://b.org/{slug}", "snippet": "b" * 200},
                {"title": "video", "url": "https://youtube.com/watch?v=1", "snippet": "v" * 600}]

    def scrape(self, url):
        return f"Full text of {url}"


def test_full_graph_with_critic_loop():
    deps = FakeDeps()
    out = run("EV batteries", deps=deps)
    m = out["metrics"]

    assert ("market size", "news") in deps.searches
    assert ("pricing trends", "web") in deps.searches          # critic-requested round ran
    assert m["research_rounds"] == 2 and deps.critic_calls == 2
    assert m["claims_removed"] == 1                            # verifier dropped claim 2
    assert m["claims_supported"] == m["claims_checked"] - 1
    assert "youtube.com" not in out["final_report"]
    assert "## Sources" in out["final_report"]
    cited = set(re.findall(r"\[(S\d+)\]", out["final_report"].split("## Sources")[0]))
    listed = set(re.findall(r"^\[(S\d+)\]", out["final_report"].split("## Sources")[1], flags=re.M))
    assert cited and cited <= listed                           # every citation resolves to a source
    assert m["critic_score"] == 8
