"""Retrieval evaluation from synopsis section 4.3: Recall@5 and Mean Reciprocal Rank.

Question set format (JSON):
    [{"question": "How are passwords hashed?",
      "relevant": ["tinyshop/auth.py:hash_password"]}]      # "path" or "path:symbol"

A retrieved chunk is a hit if its file matches and (when a symbol is given) its chunk name
equals the symbol or ends with ".symbol".
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from .models import Chunk
from .pipeline import RepoLensRAG


def load_questions(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def is_hit(chunk: Chunk, relevant: list[str]) -> bool:
    for ref in relevant:
        path, _, sym = ref.partition(":")
        if chunk.file_path != path:
            continue
        if not sym or chunk.name == sym or chunk.name.endswith("." + sym):
            return True
    return False


@dataclass
class ModeResult:
    mode: str
    recall_at_5: float
    mrr: float
    avg_query_ms: float
    misses: list[str] = field(default_factory=list)


def evaluate(rag: RepoLensRAG, repo: str, questions: list[dict], k: int = 5,
             modes: tuple[str, ...] = ("dense", "sparse", "hybrid")) -> list[ModeResult]:
    from .retriever import hybrid_search
    idx = rag._index(repo, create=False)
    results = []
    for mode in modes:
        hit5, rr, ms, misses = 0, 0.0, 0.0, []
        for q in questions:
            t0 = time.perf_counter()
            hits = hybrid_search(idx, rag.embedder, rag.cfg, q["question"], top_k=k, mode=mode)
            ms += (time.perf_counter() - t0) * 1000
            rank = next((i for i, h in enumerate(hits, 1) if is_hit(h.chunk, q["relevant"])), None)
            if rank:
                hit5 += 1
                rr += 1.0 / rank
            else:
                misses.append(q["question"])
        n = len(questions) or 1
        results.append(ModeResult(mode, hit5 / n, rr / n, ms / n, misses))
    return results


def format_report(results: list[ModeResult]) -> str:
    lines = [f"{'mode':<8} {'Recall@5':>9} {'MRR':>7} {'avg ms':>8}", "-" * 36]
    for r in results:
        lines.append(f"{r.mode:<8} {r.recall_at_5:>9.2f} {r.mrr:>7.3f} {r.avg_query_ms:>8.2f}")
    for r in results:
        if r.mode == "hybrid" and r.misses:
            lines.append("\nhybrid misses:")
            lines += [f"  - {m}" for m in r.misses]
    return "\n".join(lines)
