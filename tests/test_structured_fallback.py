import pytest

from nexus import deps as deps_mod
from nexus.deps import Deps, is_rate_limit
from nexus.schemas import Plan, SubQuestion


class FakeRunnable:
    def __init__(self, outcome):
        self.outcome = outcome

    def invoke(self, messages, config=None):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class FakeLLM:
    def __init__(self, outcomes):
        self.outcomes, self.calls = outcomes, []

    def with_structured_output(self, schema, method=None, **kwargs):
        self.calls.append(method)
        return FakeRunnable(self.outcomes[method])


def make(monkeypatch, provider, outcomes):
    monkeypatch.setattr("nexus.llm.provider", lambda: provider)
    d = Deps()
    llm = FakeLLM(outcomes)
    monkeypatch.setattr(d, "_llm", lambda writer=False: llm)
    return d, llm


PLAN = Plan(sub_questions=[SubQuestion(question="q")])
TOOL_FAIL = Exception("Error code: 400 - tool_use_failed, failed_generation: '**Sub-questions**'")


def test_groq_tries_json_schema_first(monkeypatch):
    d, llm = make(monkeypatch, "groq", {"json_schema": PLAN, "function_calling": TOOL_FAIL})
    assert d.structured(Plan, "x") == PLAN and llm.calls == ["json_schema"]


def test_falls_back_on_tool_use_failed(monkeypatch):
    d, llm = make(monkeypatch, "gemini", {"function_calling": TOOL_FAIL, "json_schema": PLAN})
    assert d.structured(Plan, "x") == PLAN and llm.calls == ["function_calling", "json_schema"]


def test_rate_limit_is_not_retried_another_way(monkeypatch):
    d, llm = make(monkeypatch, "groq", {"json_schema": Exception("Error code: 429 rate limit reached"),
                                        "function_calling": PLAN})
    with pytest.raises(Exception):
        d.structured(Plan, "x")
    assert llm.calls == ["json_schema"]


def test_is_rate_limit_ignores_words_containing_rate():
    assert not is_rate_limit(TOOL_FAIL)          # 'generation' contains 'rate'
    assert is_rate_limit(Exception("429 RESOURCE_EXHAUSTED"))
    assert deps_mod.is_rate_limit(Exception("Rate limit reached for model"))


class TextLLM(FakeLLM):
    """Fails both structured methods; plain invoke returns JSON text (JSON-mode path)."""

    def __init__(self, text):
        super().__init__({"json_schema": TOOL_FAIL, "function_calling": Exception("Failed to parse tool call arguments as JSON")})
        self.text = text

    def invoke(self, prompt, config=None):
        class M:
            content = self.text
        return M()


def test_json_mode_is_the_last_resort(monkeypatch):
    monkeypatch.setattr("nexus.llm.provider", lambda: "groq")
    d = Deps()
    llm = TextLLM('```json\n{"sub_questions": [{"question": "q", "angle": "news"}]}\n```')
    monkeypatch.setattr(d, "_llm", lambda writer=False: llm)
    out = d.structured(Plan, "plan this")
    assert out.sub_questions[0].angle == "news" and llm.calls == ["json_schema", "function_calling"]


def test_strict_schema_requires_every_field_and_drops_bounds():
    from nexus.deps import strict_schema
    from nexus.schemas import Critique, Verification

    v = strict_schema(Verification)
    verdict = v["$defs"]["Verdict"]
    assert set(verdict["required"]) == {"claim_id", "supported", "on_topic", "reason"}
    assert verdict["additionalProperties"] is False and v["additionalProperties"] is False
    assert "default" not in str(v)
    c = strict_schema(Critique)
    assert "minimum" not in c["properties"]["score"] and "maximum" not in c["properties"]["score"]


def test_json_schema_result_dict_is_validated(monkeypatch):
    d, llm = make(monkeypatch, "groq", {"json_schema": {"sub_questions": [{"question": "q", "angle": "web"}]},
                                        "function_calling": TOOL_FAIL})
    out = d.structured(Plan, "x")
    assert isinstance(out, Plan) and out.sub_questions[0].question == "q"


def test_writer_falls_back_to_worker_model_on_rate_limit(monkeypatch):
    monkeypatch.setattr("nexus.llm.model_names", lambda: ("small", "big"))
    d = Deps()
    used = []

    class M:
        def __init__(self, name):
            self.name = name

        def invoke(self, messages, config=None):
            used.append(self.name)
            if self.name == "big":
                raise Exception("Error code: 429 rate limit reached for model big (tokens per minute)")

            class R:
                content = "report"
            return R()

    monkeypatch.setattr(d, "_llm", lambda writer=False, model=None: M(model or ("big" if writer else "small")))
    assert d.text("write", writer=True) == "report" and used == ["big", "small"]
