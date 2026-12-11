"""Per-repository index: chunks + dense vectors + BM25, with incremental updates (synopsis 4.4)."""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, asdict

from .bm25 import BM25Index
from .chunker import CHUNKER_VERSION, chunk_file, discover_files, git_commit_id, read_text, sha1
from .config import Config
from .embeddings import Embedder
from .models import Chunk
from .vectorstore import VectorStore


def embed_text(c: Chunk) -> str:
    """What the embedder / BM25 actually see: path + symbol name give the model free context."""
    head = f"{c.file_path} {c.kind} {c.name}".strip()
    return f"{head}\n{c.text}"


@dataclass
class SyncStats:
    repo: str
    commit_id: str
    files_total: int = 0
    files_added: int = 0
    files_modified: int = 0
    files_removed: int = 0
    files_unchanged: int = 0
    chunks_total: int = 0
    chunks_embedded: int = 0
    seconds: float = 0.0
    full_rebuild: bool = False

    def to_dict(self):
        d = asdict(self)
        d["seconds"] = round(self.seconds, 4)
        return d


class RepoIndex:
    def __init__(self, repo: str, cfg: Config, embedder: Embedder, store: VectorStore, dir_path: str):
        self.repo, self.cfg, self.embedder, self.store, self.dir = repo, cfg, embedder, store, dir_path
        self.chunks: dict[str, Chunk] = {}
        self.files: dict[str, dict] = {}      # path -> {"hash": str, "chunk_ids": [..]}
        self.bm25 = BM25Index()
        self.commit_id = "local"
        self.embedder_name = embedder.name
        self.lock = threading.RLock()     # guards chunks/files/bm25/store against concurrent query + sync
        self._load()

    # ---- persistence ------------------------------------------------------ #
    @property
    def _manifest(self) -> str:
        return os.path.join(self.dir, "manifest.json")

    def _load(self) -> None:
        if not os.path.exists(self._manifest):
            return
        with open(self._manifest, encoding="utf-8") as f:
            m = json.load(f)
        if m.get("embedder") != self.embedder.name:
            # vectors from a different embedder are meaningless here -> start clean
            self.store.delete([c["id"] for c in m.get("chunks", [])])
            return
        self.commit_id = m.get("commit_id", "local")
        self.files = m.get("files", {})
        self.chunks = {c["id"]: Chunk.from_dict(c) for c in m.get("chunks", [])}
        for c in self.chunks.values():
            self.bm25.add(c.id, embed_text(c))

    def save(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        with open(self._manifest, "w", encoding="utf-8") as f:
            json.dump({
                "repo": self.repo, "commit_id": self.commit_id, "embedder": self.embedder_name,
                "files": self.files, "chunks": [c.to_dict() for c in self.chunks.values()],
            }, f)
        self.store.save()

    # ---- incremental sync ------------------------------------------------- #
    def _drop_file(self, path: str) -> None:
        ids = self.files.pop(path, {}).get("chunk_ids", [])
        self.store.delete(ids)
        for cid in ids:
            self.bm25.remove(cid)
            self.chunks.pop(cid, None)

    def clear(self) -> None:
        for p in list(self.files):
            self._drop_file(p)

    def sync(self, root: str, full_rebuild: bool = False, commit_id: str | None = None) -> SyncStats:
        """Index `root`. Only added/modified files are re-chunked and re-embedded;
        removed files are purged; unchanged files are left alone.

        The slow part (chunking + embedding) runs *without* the lock so /query keeps working
        on the previous index; the swap-in is quick and done under the lock."""
        t0 = time.perf_counter()
        if not os.path.isdir(root):
            raise FileNotFoundError(f"repository path not found: {root}")
        commit = commit_id or git_commit_id(root)
        st = SyncStats(repo=self.repo, commit_id=commit, full_rebuild=full_rebuild)

        current: dict[str, str] = {}
        texts: dict[str, str] = {}
        for rel in discover_files(root, self.cfg):
            text = read_text(os.path.join(root, rel))
            if text is None:
                continue
            current[rel] = sha1(CHUNKER_VERSION + "\n" + text)   # new chunker version => re-index
            texts[rel] = text
        st.files_total = len(current)

        with self.lock:
            known = {} if full_rebuild else {p: dict(v) for p, v in self.files.items()}
        removed = [p for p in known if p not in current]
        st.files_removed = len(removed)

        pending: dict[str, tuple[str, list[Chunk]]] = {}
        for rel, h in current.items():
            old = known.get(rel)
            if old and old["hash"] == h:
                st.files_unchanged += 1
                continue
            st.files_modified += bool(old)
            st.files_added += not old
            pending[rel] = (h, chunk_file(self.repo, rel, texts[rel], self.cfg, commit))

        new_chunks = [c for _, cs in pending.values() for c in cs]
        vecs = self.embedder.embed([embed_text(c) for c in new_chunks]) if new_chunks else None

        with self.lock:                                   # quick swap-in
            if full_rebuild:
                self.clear()
            for path in removed:
                self._drop_file(path)
            for rel, (h, chunks) in pending.items():
                self._drop_file(rel)
                self.files[rel] = {"hash": h, "chunk_ids": [c.id for c in chunks]}
            if new_chunks:
                self.store.add([c.id for c in new_chunks], vecs)
                for c in new_chunks:
                    self.chunks[c.id] = c
                    self.bm25.add(c.id, embed_text(c))
            self.commit_id = commit
            self.save()
            st.chunks_embedded = len(new_chunks)
            st.chunks_total = len(self.chunks)
        st.seconds = time.perf_counter() - t0
        return st

    def stats(self) -> dict:
        langs: dict[str, int] = {}
        for c in self.chunks.values():
            langs[c.file_type] = langs.get(c.file_type, 0) + 1
        return {"repo": self.repo, "commit_id": self.commit_id, "embedder": self.embedder_name,
                "files": len(self.files), "chunks": len(self.chunks), "chunks_by_language": langs}