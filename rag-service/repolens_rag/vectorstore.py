"""Vector stores. Both expose the same tiny interface so the pipeline doesn't care.

MemoryVectorStore - numpy cosine search, persisted as .npz. Zero dependencies, fine for the
                    ~500-file prototype limit in the synopsis.
ChromaVectorStore - ChromaDB (the store named in the synopsis). Lazy import; enable with
                    REPOLENS_VECTOR_STORE=chroma after `pip install chromadb`.
"""
from __future__ import annotations

import os
from typing import Protocol, Sequence

import numpy as np


class VectorStore(Protocol):
    def add(self, ids: Sequence[str], vectors: np.ndarray) -> None: ...
    def delete(self, ids: Sequence[str]) -> None: ...
    def search(self, query: np.ndarray, k: int) -> list[tuple[str, float]]: ...
    def save(self) -> None: ...
    def __len__(self) -> int: ...


class MemoryVectorStore:
    def __init__(self, path: str | None = None):
        self.path = path
        self._ids: list[str] = []
        self._mat = np.zeros((0, 0), dtype=np.float32)
        if path and os.path.exists(path):
            data = np.load(path, allow_pickle=False)
            self._ids = [str(i) for i in data["ids"]]
            self._mat = data["mat"].astype(np.float32)

    def __len__(self) -> int:
        return len(self._ids)

    def add(self, ids, vectors) -> None:
        if len(ids) == 0:
            return
        self.delete(ids)  # upsert semantics
        vectors = np.asarray(vectors, dtype=np.float32)
        self._mat = vectors if self._mat.size == 0 else np.vstack([self._mat, vectors])
        self._ids.extend(ids)

    def delete(self, ids) -> None:
        drop = set(ids)
        if not drop or not self._ids:
            return
        keep = [i for i, cid in enumerate(self._ids) if cid not in drop]
        self._ids = [self._ids[i] for i in keep]
        self._mat = self._mat[keep] if keep else np.zeros((0, 0), dtype=np.float32)

    def search(self, query, k):
        if not self._ids:
            return []
        sims = self._mat @ np.asarray(query, dtype=np.float32).reshape(-1)
        k = min(k, len(self._ids))
        top = np.argpartition(-sims, k - 1)[:k]
        top = top[np.argsort(-sims[top], kind="stable")]
        return [(self._ids[i], float(sims[i])) for i in top]

    def save(self) -> None:
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            np.savez_compressed(self.path, ids=np.array(self._ids, dtype=str), mat=self._mat)


class ChromaVectorStore:  # pragma: no cover - optional dependency
    def __init__(self, path: str, collection: str):
        try:
            import chromadb
        except ImportError as e:
            raise RuntimeError("`pip install chromadb` or set REPOLENS_VECTOR_STORE=memory") from e
        os.makedirs(path, exist_ok=True)
        self._client = chromadb.PersistentClient(path=path)
        safe = "".join(c if c.isalnum() or c in "_-" else "_" for c in collection)[:60] or "repo"
        self._col = self._client.get_or_create_collection(safe, metadata={"hnsw:space": "cosine"})

    def __len__(self) -> int:
        return self._col.count()

    def add(self, ids, vectors) -> None:
        if len(ids) == 0:
            return
        self._col.upsert(ids=list(ids), embeddings=np.asarray(vectors, dtype=np.float32).tolist())

    def delete(self, ids) -> None:
        if len(ids):
            self._col.delete(ids=list(ids))

    def search(self, query, k):
        n = self._col.count()
        if n == 0:
            return []
        r = self._col.query(query_embeddings=[np.asarray(query).tolist()], n_results=min(k, n))
        # chroma cosine distance = 1 - cos_sim
        return [(i, 1.0 - d) for i, d in zip(r["ids"][0], r["distances"][0])]

    def save(self) -> None:  # persistent client writes through
        pass


def build_vector_store(kind: str, data_dir: str, repo: str) -> VectorStore:
    safe = "".join(c if c.isalnum() or c in "_-." else "_" for c in repo)
    if kind == "memory":
        return MemoryVectorStore(os.path.join(data_dir, safe, "vectors.npz"))
    if kind == "chroma":
        return ChromaVectorStore(os.path.join(data_dir, "chroma"), safe)
    raise ValueError(f"unknown vector store {kind!r} (memory | chroma)")
