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


ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?", re.I)
WORD_RE = re.compile(r"[a-z0-9]+")
STOP = set("the a an and or of to in on for with by is are was were be been as at from that this it its than "
           "which who what how into over under about between more most less their they have has had can will".split())


def normalize_url(url: str) -> str:
    """Canonical form for deduplication (also folds arXiv abs/pdf/html and version suffixes)."""
    m = ARXIV_RE.search(url)
    if m:
        return f"https://arxiv.org/abs/{m.group(1)}"
    parts = urlsplit(url.strip())
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower().removeprefix("www."),
                       parts.path.rstrip("/"), parts.query, ""))


def _terms(text: str) -> set[str]:
    return {w for w in WORD_RE.findall(text.lower()) if w not in STOP and len(w) > 1}


def best_passages(text: str, claim: str, k: int = 2, window: int = 450) -> str:
    """The k windows of `text` that share the most terms with `claim` (numbers count double).

    Lets the verifier see the evidence wherever it sits in the page, at a fraction of the tokens.
    """
    if not text:
        return ""
    want = _terms(claim)
    if not want:
        return text[: window * k]
    step = window // 2
    scored = []
    for start in range(0, max(1, len(text) - step), step):
        chunk = text[start:start + window]
        have = _terms(chunk)
        score = sum(2 if t.isdigit() or any(c.isdigit() for c in t) else 1 for t in want & have)
        scored.append((score, start, chunk))
    top = sorted(scored, key=lambda x: (-x[0], x[1]))[:k]
    return " … ".join(c.strip() for _, _, c in sorted(top, key=lambda x: x[1]))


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
