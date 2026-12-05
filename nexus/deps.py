"""External dependencies (LLM, search, scraping) behind one small interface.

The graph only talks to `Deps`, so tests can swap in a fake without network calls.
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from bs4 import BeautifulSoup
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from nexus.config import Settings

ACADEMIC_DOMAINS = ["arxiv.org", "semanticscholar.org", "nature.com", "science.org", "acm.org",
                    "ieee.org", "springer.com", "sciencedirect.com", "pnas.org", "nih.gov"]
UA = "Mozilla/5.0 (compatible; NexusResearchBot/2.0; +https://github.com/suchiiiiiiiii/Multi-Agent-Researcher)"


def content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # Gemini can return a list of parts
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content)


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
    def _llm(self, writer: bool = False):
        from nexus.llm import make_llm, model_names

        worker, writer_model = model_names()
        name = writer_model if writer else worker
        if name not in self._llms:
            self._llms[name] = make_llm(name)
        return self._llms[name]

    def structured(self, schema, messages, writer: bool = False):
        """Structured output with a fallback between the two ways providers support it.

        Groq's gpt-oss models are more reliable in JSON-schema mode than with forced tool
        calls (which can fail with 'tool_use_failed'), so Groq tries JSON schema first.
        """
        from nexus.llm import provider

        cfg = {"callbacks": self.callbacks} if self.callbacks else None
        llm = self._llm(writer)
        methods = ["json_schema", "function_calling"] if provider() == "groq" else ["function_calling", "json_schema"]
        last_exc: Exception | None = None
        for method in methods:
            try:
                return llm.with_structured_output(schema, method=method).invoke(messages, config=cfg)
            except Exception as exc:
                if is_rate_limit(exc):
                    raise
                last_exc = exc
        raise last_exc

    def text(self, messages, writer: bool = False) -> str:
        cfg = {"callbacks": self.callbacks} if self.callbacks else None
        return content_text(self._llm(writer).invoke(messages, config=cfg).content)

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
