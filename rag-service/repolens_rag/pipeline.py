"""RepoLensRAG - the public face of the RAG module. The Node/Express backend (or the CLI)
talks to this class, directly or through api.py."""
from __future__ import annotations

import os
import shutil
import time

from .config import Config
from .embeddings import build_embedder
from .index import RepoIndex, SyncStats
from .context import select_context
from .llm import build_llm
from .models import Answer, RetrievedChunk
from .retriever import hybrid_search
from .vectorstore import build_vector_store


def _safe(repo: str) -> str:
    return "".join(c if c.isalnum() or c in "_-." else "_" for c in repo)


class RepoLensRAG:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.embedder = build_embedder(self.cfg)
        self.llm = build_llm(self.cfg)
        self._indexes: dict[str, RepoIndex] = {}

    # ---- indexing --------------------------------------------------------- #
    def has_repo(self, repo: str) -> bool:
        """True once a first indexing run has completed (manifest is written last)."""
        return os.path.exists(os.path.join(self.cfg.data_dir, _safe(repo), "manifest.json"))

    def _index(self, repo: str, create: bool = True) -> RepoIndex:
        if not create and not self.has_repo(repo):
            raise KeyError(f"repository {repo!r} has not been indexed")
        if repo not in self._indexes:
            d = os.path.join(self.cfg.data_dir, _safe(repo))
            store = build_vector_store(self.cfg.vector_store, self.cfg.data_dir, repo)
            self._indexes[repo] = RepoIndex(repo, self.cfg, self.embedder, store, d)
        return self._indexes[repo]

    def index_repo(self, path: str, repo: str | None = None, full_rebuild: bool = False,
                   commit_id: str | None = None) -> SyncStats:
        """Index (or incrementally re-index) a local checkout. `path` is whatever the
        ingestion module cloned with `git clone`."""
        repo = repo or os.path.basename(os.path.abspath(path))
        return self._index(repo).sync(path, full_rebuild=full_rebuild, commit_id=commit_id)

    def delete_repo(self, repo: str) -> None:
        idx = self._index(repo, create=False)
        idx.clear()
        self._indexes.pop(repo, None)
        shutil.rmtree(idx.dir, ignore_errors=True)

    def repos(self) -> list[str]:
        if not os.path.isdir(self.cfg.data_dir):
            return sorted(self._indexes)
        found = {d for d in os.listdir(self.cfg.data_dir)
                 if os.path.exists(os.path.join(self.cfg.data_dir, d, "manifest.json"))}
        return sorted(found | set(self._indexes))

    def stats(self, repo: str) -> dict:
        return self._index(repo, create=False).stats()

    # ---- retrieval & QA --------------------------------------------------- #
    def retrieve(self, repo: str, query: str, top_k: int | None = None, **filters) -> list[RetrievedChunk]:
        idx = self._index(repo, create=False)
        return hybrid_search(idx, self.embedder, self.cfg, query, top_k=top_k, **filters)

    def ask(self, repo: str, question: str, top_k: int | None = None, **filters) -> Answer:
        t0 = time.perf_counter()
        raw = self.retrieve(repo, question, top_k=max(self.cfg.candidates * 2, 20), **filters)
        sources = select_context(raw, max_units=top_k or self.cfg.top_k, per_unit=self.cfg.chunks_per_unit)
        t1 = time.perf_counter()
        text = self.llm.generate(question, sources)
        t2 = time.perf_counter()
        return Answer(
            question=question, answer=text, sources=sources, llm=self.llm.name,
            timings_ms={"retrieval": round((t1 - t0) * 1000, 2), "generation": round((t2 - t1) * 1000, 2),
                        "total": round((t2 - t0) * 1000, 2)},
        )
