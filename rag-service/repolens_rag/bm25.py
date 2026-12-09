"""Okapi BM25 (Robertson & Zaragoza, 2009) - self-contained, no external dependency.

Supports incremental removal/addition so the index can be updated when files
change (synopsis 4.4) without rebuilding from scratch.
"""
from __future__ import annotations

import math
from collections import Counter

from .textutil import tokenize


class BM25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self._tf: dict[str, Counter] = {}       # doc_id -> term freqs
        self._len: dict[str, int] = {}
        self._df: Counter = Counter()
        self._postings: dict[str, set[str]] = {}
        self._total_len = 0

    def __len__(self) -> int:
        return len(self._tf)

    def add(self, doc_id: str, text: str) -> None:
        if doc_id in self._tf:
            self.remove(doc_id)
        toks = tokenize(text)
        tf = Counter(toks)
        self._tf[doc_id] = tf
        self._len[doc_id] = len(toks)
        self._total_len += len(toks)
        for t in tf:
            self._df[t] += 1
            self._postings.setdefault(t, set()).add(doc_id)

    def remove(self, doc_id: str) -> None:
        tf = self._tf.pop(doc_id, None)
        if tf is None:
            return
        self._total_len -= self._len.pop(doc_id)
        for t in tf:
            self._df[t] -= 1
            self._postings[t].discard(doc_id)
            if self._df[t] <= 0:
                del self._df[t]
                del self._postings[t]

    def search(self, query: str, k: int = 10) -> list[tuple[str, float]]:
        n = len(self._tf)
        if n == 0:
            return []
        avgdl = self._total_len / n or 1.0
        scores: dict[str, float] = {}
        for term in set(tokenize(query)):
            docs = self._postings.get(term)
            if not docs:
                continue
            df = self._df[term]
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for d in docs:
                f = self._tf[d][term]
                denom = f + self.k1 * (1 - self.b + self.b * self._len[d] / avgdl)
                scores[d] = scores.get(d, 0.0) + idf * f * (self.k1 + 1) / denom
        return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
