"""Chat model selection, so Nexus is not tied to one provider.

LLM_PROVIDER = gemini | groq | mistral | ollama
Default: the first provider whose key is set (GOOGLE_API_KEY, GROQ_API_KEY, MISTRAL_API_KEY).
NEXUS_MODEL / NEXUS_WRITER_MODEL override the per-provider defaults below.
"""
from __future__ import annotations

import os

# (worker model for planner/researchers/verifier/critic, writer model for the report)
DEFAULTS = {
    "gemini": ("gemini-2.5-flash-lite", "gemini-2.5-flash-lite"),
    "groq": ("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
    "mistral": ("mistral-small-latest", "mistral-small-latest"),
    "ollama": ("qwen2.5:7b", "qwen2.5:7b"),
}


def provider() -> str:
    explicit = os.getenv("LLM_PROVIDER", "").strip().lower()
    if explicit:
        if explicit not in DEFAULTS:
            raise RuntimeError(f"Unknown LLM_PROVIDER '{explicit}' (use {', '.join(DEFAULTS)})")
        return explicit
    for key, name in (("GOOGLE_API_KEY", "gemini"), ("GROQ_API_KEY", "groq"), ("MISTRAL_API_KEY", "mistral")):
        if os.getenv(key):
            return name
    raise RuntimeError("Set GOOGLE_API_KEY, GROQ_API_KEY or MISTRAL_API_KEY, or LLM_PROVIDER=ollama, in .env")


def model_names() -> tuple[str, str]:
    worker, writer = DEFAULTS[provider()]
    worker = os.getenv("NEXUS_MODEL", worker)
    return worker, os.getenv("NEXUS_WRITER_MODEL", writer if "NEXUS_MODEL" not in os.environ else worker)


def make_llm(model: str, max_tokens: int | None = None):
    name = provider()
    if name == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=model, temperature=0, max_retries=2)
    if name == "groq":
        from langchain_groq import ChatGroq

        # Free-tier token-per-minute limits are tight; retries back off and honour retry-after.
        # gpt-oss models reason before answering: low effort + room for output avoids truncated JSON.
        # Groq counts prompt + max_tokens against the tokens-per-minute limit, so keep max_tokens modest
        # (free tier: about 8k TPM on gpt-oss-120b); the caller sets it per role.
        kwargs = {"model": model, "temperature": 0, "max_retries": 4, "max_tokens": max_tokens or 2048}
        if "gpt-oss" in model:
            kwargs["reasoning_effort"] = os.getenv("NEXUS_REASONING_EFFORT", "low")
        return ChatGroq(**kwargs)
    if name == "mistral":
        from langchain_mistralai import ChatMistralAI

        return ChatMistralAI(model=model, temperature=0, max_retries=3)
    from langchain_ollama import ChatOllama

    # Ollama's default context window (2-4k tokens) silently truncates research prompts.
    return ChatOllama(model=model, temperature=0, base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
                      num_ctx=int(os.getenv("OLLAMA_NUM_CTX", "16384")))


def describe() -> str:
    try:
        worker, writer = model_names()
        name = provider()
    except RuntimeError as exc:
        return str(exc)
    return f"{name.capitalize()} {worker}" + (f" + {writer}" if writer != worker else "")
