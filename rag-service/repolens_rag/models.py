"""Shared data types for the RAG module."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class Chunk:
    """A logical unit of a repository (function, class, doc section, or line window).

    Metadata mirrors the synopsis (section 4.4): file path, file type, commit id
    are stored alongside every chunk so incremental re-indexing is possible.
    """

    id: str
    repo: str
    file_path: str
    file_type: str          # "python", "javascript", "markdown", ...
    kind: str               # "function" | "class" | "doc" | "block" | "module"
    name: str               # function/class/heading name ("" for plain blocks)
    start_line: int
    end_line: int
    text: str
    commit_id: str = "local"
    file_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Chunk":
        return cls(**d)

    @property
    def location(self) -> str:
        return f"{self.file_path}:{self.start_line}-{self.end_line}"


@dataclass
class RetrievedChunk:
    chunk: Chunk
    score: float                       # final fused score
    dense_rank: int | None = None      # 1-based rank in the dense list (None if absent)
    sparse_rank: int | None = None     # 1-based rank in the BM25 list (None if absent)
    dense_score: float | None = None
    sparse_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        d = self.chunk.to_dict()
        d.update(
            score=round(self.score, 6),
            dense_rank=self.dense_rank,
            sparse_rank=self.sparse_rank,
            dense_score=None if self.dense_score is None else round(self.dense_score, 6),
            sparse_score=None if self.sparse_score is None else round(self.sparse_score, 6),
        )
        return d


@dataclass
class Answer:
    question: str
    answer: str
    sources: list[RetrievedChunk] = field(default_factory=list)
    llm: str = ""
    timings_ms: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "answer": self.answer,
            "llm": self.llm,
            "timings_ms": self.timings_ms,
            "sources": [s.to_dict() for s in self.sources],
        }
