from __future__ import annotations

import math
import re
from collections import Counter

TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


class BM25Index:
    """Okapi BM25 lexical index for knowledge retrieval without extra ML dependencies."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.documents: list[list[str]] = []
        self.doc_len: list[int] = []
        self.avgdl = 0.0
        self.df: Counter[str] = Counter()
        self.idf: dict[str, float] = {}
        self.n_docs = 0

    def fit(self, documents: list[str]) -> None:
        self.documents = [tokenize(doc) for doc in documents]
        self.doc_len = [len(doc) for doc in self.documents]
        self.n_docs = len(self.documents)
        self.avgdl = (sum(self.doc_len) / self.n_docs) if self.n_docs else 0.0
        self.df = Counter()
        for doc in self.documents:
            self.df.update(set(doc))
        self.idf = {
            term: math.log(1 + (self.n_docs - freq + 0.5) / (freq + 0.5))
            for term, freq in self.df.items()
        }

    def score(self, query: str) -> list[float]:
        if not self.n_docs:
            return []
        query_tokens = tokenize(query)
        scores = [0.0] * self.n_docs
        if not query_tokens:
            return scores

        for index, doc in enumerate(self.documents):
            frequencies = Counter(doc)
            length = self.doc_len[index] or 1
            score = 0.0
            for term in query_tokens:
                if term not in frequencies:
                    continue
                idf = self.idf.get(term, 0.0)
                tf = frequencies[term]
                denom = tf + self.k1 * (1 - self.b + self.b * length / (self.avgdl or 1.0))
                score += idf * (tf * (self.k1 + 1) / denom)
            scores[index] = score
        return scores
