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


class Deps:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self._llms: dict[str, Any] = {}
        self._tavily = None
        self.callbacks: list = []  # used outside LangGraph runs (baseline/evals)

    # ---- LLM -------------------------------------------------------------
    def _llm(self, writer: bool = False):
        name = self.settings.writer_model if writer else self.settings.model
        if name not in self._llms:
            from langchain_google_genai import ChatGoogleGenerativeAI

            self._llms[name] = ChatGoogleGenerativeAI(model=name, temperature=0, max_retries=2)
        return self._llms[name]

    def structured(self, schema, messages, writer: bool = False):
        cfg = {"callbacks": self.callbacks} if self.callbacks else None
        return self._llm(writer).with_structured_output(schema).invoke(messages, config=cfg)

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
