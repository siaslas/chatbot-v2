"""Exact-match detection. An exact match is always shown first.

Exact means: (1) the normalized title equals the normalized query, (2) the whole normalized title
appears inside the query (3+ words, and a large part of the query), or (3) the query is the
article's source URL. Several records may share a title; all of them are returned.
"""
from __future__ import annotations

from typing import Iterable

from ..models import Record
from ..normalize import canonical_source, normalize_text, valid_url

MIN_TITLE_WORDS_CONTAINED = 3
_DROP = {"and", "the"}  # people often type "Eviction Health" for "Eviction & Health"


def _key(text: str) -> str:
    return " ".join(w for w in normalize_text(text).split() if w not in _DROP)
MIN_TITLE_SHARE_OF_QUERY = 0.35


def find_exact(query: str, records: Iterable[Record]) -> list[tuple[Record, str]]:
    """Return [(record, kind)] with kind in exact_title | exact_contained | exact_url."""
    records = list(records)
    q = (query or "").strip()
    if not q:
        return []
    out: list[tuple[Record, str]] = []
    seen: set[str] = set()

    def add(rec: Record, kind: str) -> None:
        if rec.id not in seen:
            seen.add(rec.id)
            out.append((rec, kind))

    if valid_url(q):
        src = canonical_source(q)
        for r in records:
            if src and src == canonical_source(r.link):
                add(r, "exact_url")

    nq = _key(q)
    if not nq:
        return out
    for r in records:
        if _key(r.title) == nq:
            add(r, "exact_title")
    padded = f" {nq} "
    contained = []
    for r in records:
        nt = _key(r.title)
        if nt and len(nt.split()) >= MIN_TITLE_WORDS_CONTAINED and f" {nt} " in padded \
                and len(nt) / len(nq) >= MIN_TITLE_SHARE_OF_QUERY:
            contained.append((len(nt), r))
    for _, r in sorted(contained, key=lambda x: -x[0]):
        add(r, "exact_contained")
    # URL hits first, then equal titles, then contained titles (insertion order above already matches)
    return out
