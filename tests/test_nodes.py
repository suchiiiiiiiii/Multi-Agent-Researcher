"""Node-level checks with a scripted fake LLM."""
from nexus.config import Settings
from nexus.graph import critique, verify
from nexus.schemas import Critique, Verdict, Verification


class Scripted:
    def __init__(self, reply):
        self.settings, self.reply = Settings(), reply

    def structured(self, schema, prompt, writer=False):
        return self.reply


STATE = {
    "topic": "solid-state batteries",
    "report": "## Findings\n\nSSBs reach 400 Wh/kg [S1]. A MXene anode helps micro Li-ion cells [S2]. Costs fall [S1].",
    "sources": [{"id": "S1", "title": "a", "content": "x"}, {"id": "S2", "title": "b", "content": "y"}],
    "sub_questions": [{"question": "q", "angle": "web"}],
    "iteration": 0,
}


def test_verify_removes_unsupported_and_off_topic_claims():
    deps = Scripted(Verification(verdicts=[
        Verdict(claim_id=1, supported=True),
        Verdict(claim_id=2, supported=True, on_topic=False),
        Verdict(claim_id=3, supported=False),
    ]))
    out = verify(STATE, {"configurable": {"deps": deps}})
    assert out["report"].strip().endswith("SSBs reach 400 Wh/kg [S1].")
    v = out["verification"]
    assert (v["checked"], v["supported"], v["unsupported"], v["off_topic"]) == (3, 2, 1, 1)


def test_critic_loops_on_listed_problems_even_with_passing_score():
    deps = Scripted(Critique(score=8, weak_evidence=["cost figures rest on a blog"],
                             follow_up_questions=["solid-state battery cost per kWh company filings"]))
    out = critique(STATE, {"configurable": {"deps": deps}})
    assert out["critique"]["will_research_more"] is True
    assert out["sub_questions"][-1]["question"].startswith("solid-state battery cost")


def test_critic_accepts_clean_report():
    deps = Scripted(Critique(score=8, follow_up_questions=["more?"]))
    out = critique(STATE, {"configurable": {"deps": deps}})
    assert out["critique"]["will_research_more"] is False


class BatchDeps:
    """Verifier fake: the batch containing claim 7 fails, others are all supported."""

    def __init__(self):
        from nexus.config import Settings
        self.settings = Settings()

    def structured(self, schema, prompt, writer=False):
        import re
        ids = [int(x) for x in re.findall(r"^(\d+)\. ", prompt, flags=re.M)]
        if 7 in ids:
            raise ValueError("Failed to parse tool call arguments as JSON")
        return Verification(verdicts=[Verdict(claim_id=i, supported=True) for i in ids])


def test_failed_verifier_batch_keeps_claims_unchecked():
    report = "## F\n\n" + " ".join(f"Fact number {i} is stated here [S1]." for i in range(1, 10))
    state = {**STATE, "report": report}
    out = verify(state, {"configurable": {"deps": BatchDeps()}})
    v = out["verification"]
    assert v["unchecked"] == 3 and v["checked"] == 6 and v["supported"] == 6 and v["removed"] == []
    assert out["report"] == report  # nothing removed when a batch could not be checked


def test_critic_failure_accepts_report():
    class Broken(Scripted):
        def structured(self, schema, prompt, writer=False):
            raise ValueError("tool_use_failed")
    out = critique(STATE, {"configurable": {"deps": Broken(None)}})
    assert out["critique"]["score"] is None and out["critique"]["will_research_more"] is False
