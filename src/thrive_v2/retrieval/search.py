"""Search: exact match first, then hybrid (lexical BM25 + optional semantic) results.

Only PUBLISHED records are searchable. Relevance cutoffs are explicit so off-topic or nonsense
queries return "no match" instead of loosely related articles.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import Record, Status
from ..normalize import normalize_text
from .embedder import Embedder
from .exact import find_exact
from .lexical import BM25, tokenize

TOP_K = 5
MIN_COVERAGE = 0.34       # below this, a lexical hit is not considered relevant
LOW_CONFIDENCE_COVERAGE = 0.60
MIN_SEMANTIC = 0.30       # same cutoffs as v1 (used only when an embedder is plugged in)
LOW_CONFIDENCE_SEMANTIC = 0.50
RRF_K = 60

ABOUT_PATTERN = re.compile(
    r"^\s*(hi|hello|hey|help)\W*$|"                       # a bare greeting, not "help with eviction"
    r"^\s*(what is (the )?thrive|what is this( library| site| chatbot)?|how to use|what can you do|who are you)\b|"
    r"^\s*how (do|does) (i|this|it|the (chatbot|library|site))\s+(use|work|search|ask|start)\b|"
    r"\b(key|main|major)\b.*\b(areas|topics|themes|categories|subjects)\b.*\b(library|cover|covered|contain)", re.I)
ABOUT_TEXT = (
    "THRIVE Central Florida is a collaboration between the Central Florida Foundation and Florida "
    "Community Innovation. This library holds reviewed policy articles and case studies in five areas: "
    "Education, Healthcare, Economic Stability, Community & Social Connection, and Livability. "
    'Ask for a topic, like "resources on senior loneliness", or filter by area.')
NO_MATCH_TEXT = ("I couldn't find that in the library. Try a different topic or browse by area "
                 "(Education, Healthcare, Economic Stability, Community & Social Connection, Livability).")
INJECTION = re.compile(
    r"ignore (all )?(previous|prior|above)|disregard (the )?(above|previous)|system prompt|"
    r"you are now|act as|jailbreak|<script", re.I)
FIELD_LABELS = (("main_idea", "Main idea"), ("problems", "Problems"), ("solutions", "Solutions"), ("implement", "How to apply"))


@dataclass
class Hit:
    record: Record
    kind: str                     # exact_title | exact_contained | exact_url | hybrid
    score: float = 0.0
    coverage: float = 0.0
    similarity: float | None = None
    matched_field: str = ""
    snippet: str = ""
    via: list[str] = field(default_factory=list)

    @property
    def exact(self) -> bool:
        return self.kind.startswith("exact")


@dataclass
class SearchResult:
    status: str                   # ok | no_match | empty | about
    hits: list[Hit]
    message: str = ""
    low_confidence: bool = False

    @property
    def exact_hits(self) -> list[Hit]:
        return [h for h in self.hits if h.exact]


def split_chunks(text: str) -> list[str]:
    parts = re.split(r"\s\+\s|\n|(?<=[.!?])\s+(?=[A-Z])", text or "")
    return [p.strip() for p in parts if len(p.strip()) > 20]


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class Searcher:
    def __init__(self, records: list[Record], embedder: Embedder | None = None):
        # Defense in depth: even if a caller passes pending records, they are never searchable.
        self.records = [r for r in records if r.status is Status.PUBLISHED]
        self.embedder = embedder
        docs = [tokenize(r.title) * 3 + tokenize(r.text) for r in self.records]
        self.bm25 = BM25(docs)
        self.vecs = embedder.embed([r.text for r in self.records]) if embedder and self.records else []

    @classmethod
    def from_store(cls, store, embedder: Embedder | None = None) -> "Searcher":
        return cls(store.published(), embedder)

    # ---- explanation -------------------------------------------------------------------
    def _explain(self, rec: Record, qtokens: list[str]) -> tuple[str, str]:
        qset, best, best_n = set(qtokens), (FIELD_LABELS[0][1], rec.main_idea), -1
        for key, label in FIELD_LABELS:
            for chunk in split_chunks(getattr(rec, key)):
                n = len(qset & set(tokenize(chunk)))
                if n > best_n:
                    best, best_n = (label, chunk), n
        return best

    # ---- public API --------------------------------------------------------------------
    def search(self, query: str, areas: list[str] | None = None, k: int = TOP_K) -> SearchResult:
        query = (query or "").strip()
        if not query:
            return SearchResult("empty", [], "Type a topic to search the library.")
        if INJECTION.search(query):
            return SearchResult("no_match", [], NO_MATCH_TEXT)

        exact = [
            Hit(rec, kind, score=1.0, coverage=1.0, matched_field="Title", snippet=rec.title, via=["exact"])
            for rec, kind in find_exact(query, self.records)
        ]
        if not exact and ABOUT_PATTERN.search(query):
            return SearchResult("about", [], ABOUT_TEXT)
        exact_ids = {h.record.id for h in exact}

        hybrid, best_conf, best_cov, best_sim = self._hybrid(query, areas, exact_ids, k)
        hits = (exact + hybrid)[: max(k, len(exact))]
        if not hits:
            return SearchResult("no_match", [], NO_MATCH_TEXT)
        if exact:
            return SearchResult("ok", hits, "")
        low = best_conf
        return SearchResult("ok", hits, "These are only loosely related to your question. Try rewording it or pick an area." if low else "",
                            low_confidence=low)

    def _hybrid(self, query: str, areas, exclude: set[str], k: int):
        qt = tokenize(query)
        n = len(self.records)
        if not qt or not n:
            return [], False, 0.0, None
        allowed = [i for i, r in enumerate(self.records)
                   if (not areas or set(areas) & set(r.categories)) and r.id not in exclude]
        lex = {i: (self.bm25.score(qt, i), self.bm25.coverage(qt, i)) for i in allowed}
        sims: dict[int, float] = {}
        if self.embedder:
            qv = self.embedder.embed([query])[0]
            sims = {i: _dot(qv, self.vecs[i]) for i in allowed}

        def relevant(i: int) -> bool:
            return lex[i][1] >= MIN_COVERAGE or (i in sims and sims[i] >= MIN_SEMANTIC)

        keep = [i for i in allowed if relevant(i)]
        if not keep:
            return [], False, 0.0, None
        lex_rank = {i: r for r, i in enumerate(sorted(keep, key=lambda i: -lex[i][0]))}
        sem_rank = {i: r for r, i in enumerate(sorted(keep, key=lambda i: -sims[i]))} if sims else {}
        fused = {i: 1 / (RRF_K + lex_rank[i]) + (1 / (RRF_K + sem_rank[i]) if i in sem_rank else 0) for i in keep}
        ranked = sorted(keep, key=lambda i: (-fused[i], -lex[i][1], self.records[i].title))[:k]

        hits = []
        for i in ranked:
            label, snippet = self._explain(self.records[i], qt)
            via = (["keyword"] if lex[i][1] >= MIN_COVERAGE else []) + (["semantic"] if sims.get(i, 0) >= MIN_SEMANTIC else [])
            hits.append(Hit(self.records[i], "hybrid", fused[i], lex[i][1], sims.get(i), label, snippet, via))
        best_cov = max(lex[i][1] for i in ranked)
        best_sim = max((sims[i] for i in ranked), default=None) if sims else None
        low = best_cov < LOW_CONFIDENCE_COVERAGE and (best_sim is None or best_sim < LOW_CONFIDENCE_SEMANTIC)
        return hits, low, best_cov, best_sim
