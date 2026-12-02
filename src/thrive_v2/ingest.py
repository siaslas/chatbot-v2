"""Load the existing (legacy) literature review CSV into Records.

Legacy rows are grandfathered: missing fields do not block them (see store.audit_records for the
gap report). Only true duplicates (same source and near-identical summary, or no source and same
title and summary) are collapsed; same-title articles with different sources/summaries stay separate.
"""
from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

from .models import Record, Status
from .normalize import (
    base_id, canonical_source, is_placeholder, normalize_text, similarity, split_categories,
)
from .validate import SUMMARY_SAME

COLUMNS = {"link": "Link", "title": "Title", "authors": "Authors", "main_idea": "MainIdea",
           "problems": "Problems", "solutions": "Solutions", "categories": "THRIVE", "implement": "Implement"}


def _clean(v: object) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return "" if is_placeholder(s) else s


def load_legacy_csv(path: str | Path) -> tuple[list[Record], Counter]:
    stats: Counter = Counter()
    records: list[Record] = []
    by_source: dict[str, list[Record]] = {}
    by_title: dict[str, list[Record]] = {}
    ids: set[str] = set()
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            stats["rows"] += 1
            r = {k: _clean(row.get(col)) for k, col in COLUMNS.items()}
            if not r["title"] or "do not delete" in r["title"].lower():
                stats["skipped_placeholder"] += 1
                continue
            link = r["link"] if r["link"].startswith("http") else ""
            cats, _ = split_categories(r["categories"])
            src, nt = canonical_source(link), normalize_text(r["title"])
            pool = by_source.get(src, []) if src else by_title.get(nt, [])
            if any(similarity(r["main_idea"], p.main_idea) >= SUMMARY_SAME for p in pool):
                stats["collapsed_exact_duplicates"] += 1
                continue
            rid = base = base_id(r["title"], link, r["authors"])
            n = 2
            while rid in ids:
                rid, n = f"{base}-{n}", n + 1
            ids.add(rid)
            rec = Record(rid, r["title"], link, r["authors"], r["main_idea"], r["problems"],
                         r["solutions"], r["implement"], cats, Status.PUBLISHED)
            records.append(rec)
            if src:
                by_source.setdefault(src, []).append(rec)
            by_title.setdefault(nt, []).append(rec)
    stats["articles"] = len(records)
    return records, stats
