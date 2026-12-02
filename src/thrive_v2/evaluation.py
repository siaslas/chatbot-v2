"""Reliability evaluation: golden queries, metrics, and the no-regression gate.

Golden CSV columns: query, kind, expected, n_exact, source, note
  kind = positive  -> a title fragment in `expected` (|-separated) must appear in the top 5
  kind = exact     -> the expected article must be the FIRST result and flagged exact
  kind = shared    -> at least `n_exact` records with that title must be returned as exact matches
  kind = negative  -> status must be no_match (a low-confidence result is a miss)
  kind = about     -> status must be about (library overview)
Also checked for every published article: searching its own title returns it as an exact match.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import normalize_text
from .retrieval import Searcher

METRICS = ("recall_at_5", "mrr", "exact_at_1", "shared_title_ok", "no_match_accuracy", "about_ok", "self_title_exact")


@dataclass
class Report:
    metrics: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)  # negatives answered with a low-confidence list
    golden_rows: int = 0


def load_golden(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _match(title: str, fragments: list[str]) -> bool:
    nt = normalize_text(title)
    return any(normalize_text(f) in nt for f in fragments if f.strip())


def evaluate(searcher: Searcher, golden: list[dict], k: int = 5) -> Report:
    rep = Report(golden_rows=len(golden))
    tally: dict[str, list[float]] = {m: [] for m in METRICS}
    for row in golden:
        q, kind = row["query"], row["kind"]
        frags = [x for x in (row.get("expected") or "").split("|") if x.strip()]
        res = searcher.search(q, k=k)
        titles = [h.record.title for h in res.hits]
        if kind == "positive":
            rank = next((i + 1 for i, t in enumerate(titles[:k]) if _match(t, frags)), None)
            tally["recall_at_5"].append(1.0 if rank else 0.0)
            tally["mrr"].append(1.0 / rank if rank else 0.0)
            if not rank:
                rep.failures.append(f"[positive] {q!r} expected {frags} got {[t[:40] for t in titles]} ({res.status})")
        elif kind == "exact":
            ok = bool(res.hits) and res.hits[0].exact and _match(res.hits[0].record.title, frags)
            tally["exact_at_1"].append(1.0 if ok else 0.0)
            if not ok:
                rep.failures.append(f"[exact] {q!r} expected {frags} got {[(h.kind, h.record.title[:40]) for h in res.hits[:2]]}")
        elif kind == "shared":
            need = int(row.get("n_exact") or 2)
            got = [h for h in res.exact_hits if _match(h.record.title, frags)]
            ok = len(got) >= need and all(h.exact for h in res.hits[:need])
            tally["shared_title_ok"].append(1.0 if ok else 0.0)
            if not ok:
                rep.failures.append(f"[shared] {q!r} needed {need} exact hits, got {len(got)}")
        elif kind == "negative":
            ok = res.status == "no_match"
            tally["no_match_accuracy"].append(1.0 if ok else 0.0)
            if not ok:
                rep.failures.append(f"[negative] {q!r} returned {res.status} {[t[:40] for t in titles]}")
                if res.low_confidence:
                    rep.soft.append(q)
        elif kind == "about":
            ok = res.status == "about"
            tally["about_ok"].append(1.0 if ok else 0.0)
            if not ok:
                rep.failures.append(f"[about] {q!r} returned {res.status}")
        else:
            raise ValueError(f"Unknown golden kind: {kind}")

    for r in searcher.records:  # every published article must be findable by its own title
        res = searcher.search(r.title, k=k)
        ok = any(h.exact and h.record.id == r.id for h in res.hits)
        tally["self_title_exact"].append(1.0 if ok else 0.0)
        if not ok:
            rep.failures.append(f"[self_title] {r.title[:60]!r} ({r.id}) not returned as exact match")

    for m, vals in tally.items():
        if vals:
            rep.metrics[m] = round(sum(vals) / len(vals), 4)
            rep.counts[m] = len(vals)
    return rep


def compare_to_baseline(rep: Report, baseline: dict, mode: str = "lexical") -> list[str]:
    """Return regression messages (empty list = gate passes). Baselines are stored per mode."""
    baseline = baseline.get(mode)
    if baseline is None:
        return [f"no baseline recorded for mode '{mode}'; run with --update-baseline"]
    problems = []
    if rep.golden_rows < baseline.get("golden_rows", 0):
        problems.append(f"golden set shrank: {rep.golden_rows} < {baseline['golden_rows']} (hard cases may not be removed silently)")
    for m, base in baseline.get("metrics", {}).items():
        cur = rep.metrics.get(m)
        if cur is None:
            problems.append(f"{m}: metric missing (baseline {base})")
        elif cur < base - 1e-9:
            problems.append(f"{m}: {cur} < baseline {base}")
    return problems


def save_baseline(rep: Report, path: str | Path, note: str = "", mode: str = "lexical") -> None:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    data[mode] = {"metrics": rep.metrics, "counts": rep.counts, "golden_rows": rep.golden_rows, "note": note}
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
