"""Stdlib BM25 with a light stemmer and IDF-weighted query coverage (used for relevance cutoffs)."""
from __future__ import annotations

import math
import re
from collections import Counter

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with", "about", "are", "is", "there",
    "what", "which", "who", "how", "do", "does", "i", "we", "you", "me", "my", "can", "any", "some",
    "out", "resources", "resource", "articles", "article", "papers", "paper", "information", "info",
    "find", "show", "give", "need", "want", "looking", "help", "please", "be", "by", "at", "as", "it",
    "that", "this", "these", "those", "from", "have", "has", "their", "them", "tell", "me", "us",
}


def stem(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 5 and tok.endswith("sses"):
        return tok[:-2]
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        tok = tok[:-1]
    if len(tok) > 5 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) > 4 and tok.endswith("ed"):
        return tok[:-2]
    return tok


def tokenize(text: str) -> list[str]:
    toks = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [stem(t) for t in toks if t not in STOPWORDS and len(t) > 1]


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs = docs
        self.n = len(docs)
        self.tf = [Counter(d) for d in docs]
        self.dl = [len(d) for d in docs]
        self.avgdl = (sum(self.dl) / self.n) if self.n else 0.0
        df: Counter = Counter()
        for d in docs:
            df.update(set(d))
        self.df = df

    def idf(self, term: str) -> float:
        df = self.df.get(term, 0)  # unseen terms get the maximum idf, so they cannot be ignored
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def score(self, query: list[str], i: int) -> float:
        tf, dl, s = self.tf[i], self.dl[i], 0.0
        for t in set(query):
            f = tf.get(t, 0)
            if f:
                s += self.idf(t) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1)))
        return s

    def coverage(self, query: list[str], i: int) -> float:
        """Share of the query's IDF weight that this document contains (0..1)."""
        terms = set(query)
        total = sum(self.idf(t) for t in terms)
        if not total:
            return 0.0
        return sum(self.idf(t) for t in terms if t in self.tf[i]) / total
