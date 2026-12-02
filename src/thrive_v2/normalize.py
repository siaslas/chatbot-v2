"""Text, URL and category normalization used for validation and duplicate detection."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit

PLACEHOLDERS = {
    "", "--", "n a", "na", "none", "tbd", "unsure", "unknown", "todo", "null", "nan",
    "pending", "not available",
}

CATEGORY_ALIASES = {
    "education": "Education",
    "healthcare": "Healthcare",
    "economicstability": "Economic Stability",
    "communitysocial": "Community & Social Connection",
    "communitysocialconnection": "Community & Social Connection",
    "livability": "Livability",
    "closedloopreferrals": "Closed-Loop Referrals",
}
CATEGORIES = tuple(dict.fromkeys(CATEGORY_ALIASES.values()))

_TRACKING = {"fbclid", "gclid", "ref", "usp", "source", "mc_cid", "mc_eid", "igshid"}
_GDRIVE_ID = re.compile(r"/(?:file|document|spreadsheets|presentation|forms)/d/([\w-]+)")


@lru_cache(maxsize=50_000)
def _norm(raw: str) -> str:
    s = unicodedata.normalize("NFKC", raw).lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_text(value: object) -> str:
    return _norm(str(value or ""))


@lru_cache(maxsize=50_000)
def _words(norm: str) -> Counter:
    return Counter(norm.split())


def is_placeholder(value: object) -> bool:
    raw = str(value if value is not None else "").strip().lower()
    return raw in PLACEHOLDERS or raw in {"-", "--"} or normalize_text(raw) in PLACEHOLDERS


def valid_url(url: str) -> bool:
    url = (url or "").strip()
    if not url or re.search(r"\s", url):
        return False
    p = urlsplit(url)
    return p.scheme in ("http", "https") and "." in p.netloc


def canonical_source(url: str) -> str:
    """A stable identity for a source: Drive file id, DOI, or host+path without tracking noise."""
    url = (url or "").strip()
    if not valid_url(url):
        return ""
    p = urlsplit(url)
    host = p.netloc.lower().split("@")[-1]
    if host.startswith("www."):
        host = host[4:]
    if host in ("drive.google.com", "docs.google.com"):
        m = _GDRIVE_ID.search(p.path)
        if m:
            return f"gdrive:{m.group(1)}"
        q = dict(parse_qsl(p.query))
        if q.get("id"):
            return f"gdrive:{q['id']}"
    if host in ("doi.org", "dx.doi.org"):
        return "doi:" + p.path.lstrip("/").lower()
    query = sorted(
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if k.lower() not in _TRACKING and not k.lower().startswith("utm_")
    )
    path = p.path.rstrip("/")
    return f"{host}{path}" + (f"?{urlencode(query)}" if query else "")


def normalize_category(label: str) -> str:
    stripped = re.sub(r"\(.*?\)", "", str(label or ""))
    return CATEGORY_ALIASES.get(re.sub(r"[^a-z]", "", stripped.lower()), "")


def split_categories(value: str | list[str] | None) -> tuple[list[str], list[str]]:
    """Return (recognized canonical areas, unrecognized labels)."""
    if value is None:
        return [], []
    items = value if isinstance(value, list) else [value]
    parts = [piece for item in items for piece in re.split(r"[;\n,]", str(item))]
    good: list[str] = []
    bad: list[str] = []
    for part in parts:
        part = str(part).strip()
        if not part or is_placeholder(part):
            continue
        canon = normalize_category(part)
        if canon:
            if canon not in good:
                good.append(canon)
        else:
            bad.append(part)
    return good, bad


def similarity(a: object, b: object) -> float:
    """0..1 text similarity on normalized text (1.0 means identical after normalization)."""
    a, b = normalize_text(a), normalize_text(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    sm = SequenceMatcher(None, a, b, autojunk=False)
    if sm.real_quick_ratio() < 0.5 or sm.quick_ratio() < 0.5:
        return sm.quick_ratio() if sm.quick_ratio() < 0.5 else 0.5
    return sm.ratio()


def is_similar(a: object, b: object, threshold: float) -> bool:
    """True if the texts' similarity() is at least `threshold`, without paying for a full diff on
    obviously different texts. The length bound is exact; the word-overlap prefilter only skips
    pairs that share well under 60% of their words, which cannot be near-identical."""
    a, b = normalize_text(a), normalize_text(b)
    if not a or not b:
        return False
    if a == b:
        return True
    if 2 * min(len(a), len(b)) / (len(a) + len(b)) < threshold:  # SequenceMatcher.ratio upper bound
        return False
    wa, wb = _words(a), _words(b)
    if sum((wa & wb).values()) / max(sum(wa.values()), sum(wb.values())) < 0.6:
        return False
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= threshold


def base_id(title: str, link: str, authors: str = "") -> str:
    """Stable id from title + source. The store adds a suffix if two records still collide."""
    source = canonical_source(link) or normalize_text(authors)
    return hashlib.sha1(f"{normalize_text(title)}|{source}".encode("utf-8")).hexdigest()[:16]
