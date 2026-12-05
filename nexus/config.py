from __future__ import annotations

import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    model: str = os.getenv("NEXUS_MODEL", "gemini-2.5-flash-lite")
    writer_model: str = os.getenv("NEXUS_WRITER_MODEL", os.getenv("NEXUS_MODEL", "gemini-2.5-flash-lite"))
    max_sub_questions: int = _int("NEXUS_MAX_SUB_QUESTIONS", 4)
    results_per_query: int = _int("NEXUS_RESULTS_PER_QUERY", 5)
    pages_per_question: int = _int("NEXUS_PAGES_PER_QUESTION", 3)
    max_followups: int = _int("NEXUS_MAX_FOLLOWUPS", 3)
    max_iterations: int = _int("NEXUS_MAX_ITERATIONS", 2)  # critic-triggered research rounds
    critic_threshold: int = _int("NEXUS_CRITIC_THRESHOLD", 7)
    scrape_chars: int = _int("NEXUS_SCRAPE_CHARS", 4000)
    excerpt_chars: int = _int("NEXUS_EXCERPT_CHARS", 1500)
    http_timeout: float = float(os.getenv("NEXUS_HTTP_TIMEOUT", "10"))
