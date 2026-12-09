"""Hybrid retrieval: dense (embeddings) + sparse (BM25) fused with Reciprocal Rank Fusion.

RRF is used instead of a weighted score sum because cosine similarities and BM25 scores live
on incompatible scales; ranks are comparable. (Cormack et al., 2009.)
"""
from __future__ import annotations

from .config import Config
from .embeddings import Embedder
from .index import RepoIndex
from .models import RetrievedChunk


def hybrid_search(
    index: RepoIndex,
    embedder: Embedder,
    cfg: Config,
    query: str,
    top_k: int | None = None,
    file_type: str | None = None,
    path_prefix: str | None = None,
    mode: str = "hybrid",          # "hybrid" | "dense" | "sparse"  (useful for ablations in evaluation)
) -> list[RetrievedChunk]:
    with index.lock:
        return _search(index, embedder, cfg, query, top_k, file_type, path_prefix, mode)


def _search(index, embedder, cfg, query, top_k, file_type, path_prefix, mode):
    top_k = top_k or cfg.top_k
    filtering = bool(file_type or path_prefix)
    n = cfg.candidates * (4 if filtering else 1)

    def ok(cid: str) -> bool:
        c = index.chunks.get(cid)
        if c is None:
            return False
        if file_type and c.file_type != file_type:
            return False
        if path_prefix and not c.file_path.startswith(path_prefix):
            return False
        return True

    dense: list[tuple[str, float]] = []
    sparse: list[tuple[str, float]] = []
    if mode in ("hybrid", "dense"):
        qv = embedder.embed([query])[0]
        dense = [(i, s) for i, s in index.store.search(qv, n) if s > 0 and ok(i)][: cfg.candidates]
    if mode in ("hybrid", "sparse"):
        sparse = [(i, s) for i, s in index.bm25.search(query, n) if ok(i)][: cfg.candidates]

    fused: dict[str, RetrievedChunk] = {}
    for rank, (cid, s) in enumerate(dense, 1):
        r = fused.setdefault(cid, RetrievedChunk(index.chunks[cid], 0.0))
        r.dense_rank, r.dense_score = rank, s
        r.score += cfg.dense_weight / (cfg.rrf_k + rank)
    for rank, (cid, s) in enumerate(sparse, 1):
        r = fused.setdefault(cid, RetrievedChunk(index.chunks[cid], 0.0))
        r.sparse_rank, r.sparse_score = rank, s
        r.score += cfg.sparse_weight / (cfg.rrf_k + rank)

    ranked = sorted(fused.values(), key=lambda r: (-r.score, r.chunk.id))
    return ranked[:top_k]
