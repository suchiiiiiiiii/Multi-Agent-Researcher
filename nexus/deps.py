"""External dependencies (LLM, search, scraping) behind one small interface.

The graph only talks to `Deps`, so tests can swap in a fake without network calls.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import httpx
from bs4 import BeautifulSoup
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from nexus.config import Settings

log = logging.getLogger("nexus.deps")

ACADEMIC_DOMAINS = ["arxiv.org", "semanticscholar.org", "nature.com", "science.org", "acm.org",
                    "ieee.org", "springer.com", "sciencedirect.com", "pnas.org", "nih.gov"]
UA = "Mozilla/5.0 (compatible; NexusResearchBot/2.0; +https://github.com/suchiiiiiiiii/Multi-Agent-Researcher)"


def content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # Gemini can return a list of parts
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content)


def strict_schema(model) -> dict:
    """JSON schema for constrained decoding: every field required, no extra keys, no defaults or bounds.

    Groq's strict mode (gpt-oss models) guarantees output that matches this exactly; the result is then
    validated against the normal Pydantic model, which still applies defaults and coercion.
    """
    import copy

    schema = copy.deepcopy(model.model_json_schema())

    def walk(node):
        if isinstance(node, dict):
            for key in ("default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
                node.pop(key, None)
            if node.get("type") == "object" or "properties" in node:
                node["required"] = list(node.get("properties", {}))
                node["additionalProperties"] = False
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    schema["title"] = model.__name__
    schema.setdefault("description", (model.__doc__ or model.__name__).strip())
    return schema


def is_rate_limit(exc: Exception) -> bool:
    """True for HTTP 429 / quota errors (checked by status and wording, not loose substrings)."""
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if status == 429:
        return True
    text = str(exc).lower()
    return any(k in text for k in ("429", "rate limit", "rate_limit", "resource_exhausted", "quota"))


class Deps:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self._llms: dict[str, Any] = {}
        self._tavily = None
        self.callbacks: list = []  # used outside LangGraph runs (baseline/evals)

    # ---- LLM -------------------------------------------------------------
    def _llm(self, writer: bool = False, model: str | None = None):
        from nexus.llm import make_llm, model_names

        worker, writer_model = model_names()
        name = model or (writer_model if writer else worker)
        limit = int(os.getenv("NEXUS_WRITER_MAX_TOKENS", "4096")) if writer else int(os.getenv("NEXUS_MAX_OUTPUT_TOKENS", "2048"))
        key = f"{name}:{limit}"
        if key not in self._llms:
            self._llms[key] = make_llm(name, max_tokens=limit)
        return self._llms[key]

    def structured(self, schema, messages, writer: bool = False):
        """Structured output, trying the ways providers support it until one parses.

        Order on Groq: JSON schema, tool calling, then plain JSON mode parsed by Pydantic.
        Rate-limit errors are raised immediately (they will not succeed another way).
        """
        from nexus.llm import provider

        cfg = {"callbacks": self.callbacks} if self.callbacks else None
        llm = self._llm(writer)
        first = ["json_schema", "function_calling"] if provider() == "groq" else ["function_calling", "json_schema"]
        last_exc: Exception | None = None
        for method in first + ["json_mode"]:
            try:
                if method == "json_mode":
                    return self._json_mode(llm, schema, messages, cfg)
                if method == "json_schema":
                    out = llm.with_structured_output(strict_schema(schema), method="json_schema", strict=True
                                                     ).invoke(messages, config=cfg)
                    return out if isinstance(out, schema) else schema.model_validate(out)
                return llm.with_structured_output(schema, method=method).invoke(messages, config=cfg)
            except Exception as exc:
                if is_rate_limit(exc):
                    raise
                log.warning("structured output via %s failed for %s: %s", method, schema.__name__, str(exc)[:200])
                last_exc = exc
        raise last_exc

    @staticmethod
    def _json_mode(llm, schema, messages, cfg):
        """Ask for a bare JSON object matching the schema and validate it ourselves."""
        import json as _json

        instructions = ("\n\nRespond with ONLY a JSON object (no prose, no code fences) matching this JSON schema:\n"
                        + _json.dumps(schema.model_json_schema()))
        prompt = messages + instructions if isinstance(messages, str) else messages
        raw = content_text(llm.invoke(prompt, config=cfg).content).strip()
        if raw.startswith("```"):
            raw = raw.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
        start, end = raw.find("{"), raw.rfind("}")
        return schema.model_validate_json(raw[start:end + 1])

    def text(self, messages, writer: bool = False) -> str:
        cfg = {"callbacks": self.callbacks} if self.callbacks else None
        try:
            return content_text(self._llm(writer).invoke(messages, config=cfg).content)
        except Exception as exc:
            from nexus.llm import model_names

            worker, writer_model = model_names()
            if not (writer and is_rate_limit(exc) and worker != writer_model):
                raise
            # The writer model's quota is separate from the worker's: fall back instead of failing the run.
            log.warning("writer model %s rate-limited; writing with %s instead", writer_model, worker)
            return content_text(self._llm(True, model=worker).invoke(messages, config=cfg).content)

    # ---- Search ----------------------------------------------------------
    def search(self, query: str, angle: str, k: int) -> list[dict]:
        if self._tavily is None:
            from tavily import TavilyClient

            self._tavily = TavilyClient(api_key=os.environ["TAVILY_API_KEY"])
        kwargs: dict[str, Any] = {"query": query, "max_results": k}
        if angle == "news":
            kwargs["topic"] = "news"
        elif angle == "academic":
            kwargs["include_domains"] = ACADEMIC_DOMAINS
        results = self._tavily.search(**kwargs).get("results", [])
        return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
                for r in results]

    # ---- Scrape ----------------------------------------------------------
    @retry(stop=stop_after_attempt(2), wait=wait_exponential(min=0.5, max=2),
           retry=retry_if_exception_type(httpx.TransportError), reraise=True)
    def _get(self, url: str) -> httpx.Response:
        return httpx.get(url, timeout=self.settings.http_timeout, follow_redirects=True,
                         headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})

    def scrape(self, url: str) -> str:
        """Readable page text, or '' when the page cannot be fetched or is not HTML."""
        try:
            resp = self._get(url)
        except httpx.HTTPError:
            return ""
        if resp.status_code >= 400 or "html" not in resp.headers.get("content-type", ""):
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
            tag.decompose()
        main = soup.find("article") or soup.find("main") or soup.body or soup
        text = " ".join(main.get_text(separator=" ", strip=True).split())
        return text[: self.settings.scrape_chars]
