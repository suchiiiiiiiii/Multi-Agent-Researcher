"""Pure helpers for the source registry and claim-level citations."""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

CITE_RE = re.compile(r"\[(S\d+)\]")
MULTI_CITE_RE = re.compile(r"\[\s*(S\d+(?:\s*[,;]\s*S\d+)+)\s*\]")
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
LIST_PREFIX_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)")

CREDIBLE = ("reuters", "apnews", "bloomberg", "ft.com", "nature.com", "arxiv.org", "science.org",
            ".gov", ".edu", "who.int", "oecd.org", "europa.eu", "investopedia")
WEAK = ("marketresearch", "dataintelo", "marketsandmarkets", "precedenceresearch", "/blogs/", "medium.com",
        "linkedin.com/pulse")
LOW_VALUE = ("youtube.com", "tiktok.com", "facebook.com", "instagram.com", "pinterest.")


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower().removeprefix("www."),
                       parts.path.rstrip("/"), parts.query, ""))


def rank_results(results: list[dict]) -> list[dict]:
    """Prefer credible domains and substantive snippets; drop video/social links."""
    def score(r: dict) -> float:
        url = r.get("url", "").lower()
        s = 3.0 if any(d in url for d in CREDIBLE) else 0.0
        s -= 2.0 if any(d in url for d in WEAK) else 0.0
        return s + min(len(r.get("snippet", "")), 600) / 200

    kept = [r for r in results if r.get("url") and not any(d in r["url"].lower() for d in LOW_VALUE)]
    return sorted(kept, key=score, reverse=True)


def register_sources(raw_sources: list[dict]) -> list[dict]:
    """Deduplicate by URL and assign stable ids S1..Sn in first-seen order."""
    registry: dict[str, dict] = {}
    for src in raw_sources:
        key = normalize_url(src["url"])
        if key not in registry:
            registry[key] = {**src, "id": f"S{len(registry) + 1}"}
        elif len(src.get("content", "")) > len(registry[key].get("content", "")):
            registry[key]["content"] = src["content"]
    return list(registry.values())


def _sentences(line: str) -> tuple[str, list[str]]:
    m = LIST_PREFIX_RE.match(line)
    prefix = m.group(1) if m else ""
    return prefix, SENT_SPLIT_RE.split(line[len(prefix):])


def extract_cited_claims(report: str) -> list[dict]:
    """Every sentence that carries at least one [S#] citation."""
    claims = []
    for line in report.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        for sent in _sentences(line)[1]:
            ids = CITE_RE.findall(sent)
            if ids:
                claims.append({"id": len(claims) + 1, "text": sent.strip(), "sources": sorted(set(ids))})
    return claims


def remove_sentences(report: str, sentences: set[str]) -> str:
    """Remove the given sentences; drop list items or paragraphs left empty."""
    if not sentences:
        return report
    out = []
    for line in report.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            out.append(line)
            continue
        prefix, sents = _sentences(line)
        kept = [s for s in sents if s.strip() not in sentences]
        if kept:
            out.append(prefix + " ".join(kept))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def normalize_citations(report: str) -> str:
    """Turn grouped citations like [S3, S6] into [S3][S6] so every citation is parsed the same way."""
    return MULTI_CITE_RE.sub(lambda m: "".join(f"[{x.strip()}]" for x in re.split(r"[,;]", m.group(1))), report)


def strip_unknown_citations(report: str, valid_ids: set[str]) -> str:
    return CITE_RE.sub(lambda m: m.group(0) if m.group(1) in valid_ids else "", report)


def citation_coverage(report: str, min_chars: int = 40) -> float:
    """Share of substantive prose sentences that carry a citation."""
    total = cited = 0
    for line in report.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        for sent in _sentences(line)[1]:
            if len(sent.strip()) >= min_chars:
                total += 1
                cited += bool(CITE_RE.search(sent))
    return round(cited / total, 3) if total else 0.0


def cited_ids(report: str) -> list[str]:
    seen: list[str] = []
    for sid in CITE_RE.findall(report):
        if sid not in seen:
            seen.append(sid)
    return seen
