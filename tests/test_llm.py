import pytest

from nexus import llm


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("LLM_PROVIDER", "GOOGLE_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY", "NEXUS_MODEL", "NEXUS_WRITER_MODEL"):
        monkeypatch.delenv(k, raising=False)


def test_provider_from_keys_and_override(monkeypatch):
    with pytest.raises(RuntimeError):
        llm.provider()
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert llm.provider() == "groq"
    monkeypatch.setenv("GOOGLE_API_KEY", "y")
    assert llm.provider() == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert llm.provider() == "groq"


def test_groq_defaults_split_worker_and_writer(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert llm.model_names() == ("openai/gpt-oss-20b", "openai/gpt-oss-120b")
    monkeypatch.setenv("NEXUS_MODEL", "custom")
    assert llm.model_names() == ("custom", "custom")
    monkeypatch.setenv("NEXUS_WRITER_MODEL", "big")
    assert llm.model_names() == ("custom", "big")
    assert llm.describe() == "Groq custom + big"


def test_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(RuntimeError):
        llm.provider()
