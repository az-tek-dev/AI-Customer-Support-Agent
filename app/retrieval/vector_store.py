from __future__ import annotations

import json
from pathlib import Path

import numpy as np


class VectorStore:
    """Simple on-disk cosine similarity store for optional embedding retrieval."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.ids: list[str] = []
        self.matrix: np.ndarray | None = None

    def clear(self) -> None:
        self.ids = []
        self.matrix = None

    def add(self, ids: list[str], vectors: list[list[float]]) -> None:
        if not ids:
            return
        incoming = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(incoming, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        incoming = incoming / norms
        if self.matrix is None:
            self.ids = list(ids)
            self.matrix = incoming
            return
        self.ids.extend(ids)
        self.matrix = np.vstack([self.matrix, incoming])

    def search(self, query_vector: list[float], top_k: int = 5) -> list[tuple[str, float]]:
        if self.matrix is None or not self.ids:
            return []
        query = np.asarray(query_vector, dtype=np.float32)
        norm = np.linalg.norm(query)
        if norm == 0:
            return []
        query = query / norm
        scores = self.matrix @ query
        top_k = min(top_k, len(self.ids))
        indices = np.argpartition(-scores, top_k - 1)[:top_k]
        ranked = sorted(((self.ids[i], float(scores[i])) for i in indices), key=lambda item: item[1], reverse=True)
        return ranked

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ids": self.ids,
            "vectors": self.matrix.tolist() if self.matrix is not None else [],
        }
        self.path.write_text(json.dumps(payload), encoding="utf-8")

    def load(self) -> bool:
        if not self.path.exists():
            return False
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.ids = payload.get("ids", [])
        vectors = payload.get("vectors", [])
        self.matrix = np.asarray(vectors, dtype=np.float32) if vectors else None
        return True
