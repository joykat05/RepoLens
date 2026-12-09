"""Embedding backends (synopsis 4.1 step 3).

DummyEmbedder   - deterministic hashing-trick embedder. No model download, no network,
                  instant. Not *really* semantic, but it is code-aware (identifier
                  sub-words + character trigrams) so retrieval demos behave sensibly.
UniXcoderEmbedder - the real thing (microsoft/unixcoder-base). Needs `torch` and
                  `transformers`; imported lazily so the dummy path stays dependency-free.
RemoteEmbedder  - client for the "shared cloud-hosted embedding service" in the synopsis
                  (server: repolens_rag/embedding_server.py).
"""
from __future__ import annotations

import hashlib
from typing import Protocol, Sequence

import numpy as np

from .config import Config
from .textutil import tokenize


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> np.ndarray: ...


def _stable_hash(s: str) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8).digest(), "little")


class DummyEmbedder:
    name = "dummy-hash"

    def __init__(self, dim: int = 384):
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        toks = tokenize(text)
        for t in toks:
            h = _stable_hash(t)
            v[h % self.dim] += 1.0 if (h >> 33) & 1 else -1.0       # signed hashing trick
            if len(t) >= 5:                                         # char trigrams -> fuzzy matches
                for i in range(len(t) - 2):
                    g = _stable_hash("#" + t[i:i + 3])
                    v[g % self.dim] += 0.25 if (g >> 33) & 1 else -0.25
        # sub-linear tf damping then L2 normalise
        v = np.sign(v) * np.sqrt(np.abs(v))
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self._vec(t) for t in texts])


class UniXcoderEmbedder:
    """Mean-pooled UniXcoder embeddings (as in the model card)."""

    def __init__(self, model_name: str = "microsoft/unixcoder-base", max_len: int = 512, batch: int = 8):
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "UniXcoder needs `pip install torch transformers`. "
                "Use REPOLENS_EMBEDDER=dummy until the shared embedding service is ready."
            ) from e
        self._torch = torch
        self.name = model_name
        self.max_len, self.batch = max_len, batch
        self.tok = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModel.from_pretrained(model_name).eval()
        self.dim = self.model.config.hidden_size

    def _encode(self, text: str) -> list[int]:
        """Input format from the UniXcoder model card, encoder-only mode:
        [CLS] <encoder-only> [SEP] tokens... [SEP]"""
        t = self.tok
        toks = t.tokenize(text)[: self.max_len - 4]
        toks = [t.cls_token, "<encoder-only>", t.sep_token] + toks + [t.sep_token]
        return t.convert_tokens_to_ids(toks)

    def embed(self, texts: Sequence[str]) -> np.ndarray:  # pragma: no cover
        torch = self._torch
        out = []
        pad = self.tok.pad_token_id
        with torch.no_grad():
            for i in range(0, len(texts), self.batch):
                ids = [self._encode(x) for x in texts[i:i + self.batch]]
                width = max(len(x) for x in ids)
                tensor = torch.tensor([x + [pad] * (width - len(x)) for x in ids])
                mask = tensor.ne(pad)
                hidden = self.model(tensor, attention_mask=mask)[0]
                m = mask.unsqueeze(-1).to(hidden.dtype)
                pooled = (hidden * m).sum(1) / m.sum(1)
                out.append(torch.nn.functional.normalize(pooled, dim=1).cpu().numpy())
        return np.vstack(out).astype(np.float32) if out else np.zeros((0, self.dim), np.float32)


class RemoteEmbedder:
    """Client for repolens_rag.embedding_server (or anything speaking the same 2 endpoints)."""

    def __init__(self, url: str, api_key: str = "", batch: int = 32, timeout: float = 120.0):
        import httpx
        self._httpx = httpx
        self.url = url.rstrip("/")
        self.batch, self.timeout = batch, timeout
        self.headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        try:
            info = httpx.get(f"{self.url}/health", headers=self.headers, timeout=15).json()
        except (httpx.HTTPError, ValueError) as e:
            raise RuntimeError(f"cannot reach the embedding service at {self.url} ({type(e).__name__})") from e
        self.name, self.dim = info["model"], int(info["dim"])      # same name as local model => same vectors

    def _post(self, texts: list[str]) -> np.ndarray:
        httpx = self._httpx
        last: Exception | None = None
        for attempt in range(3):
            try:
                r = httpx.post(f"{self.url}/embed", json={"texts": texts}, headers=self.headers, timeout=self.timeout)
                if r.status_code == 401:
                    raise RuntimeError("embedding service rejected the API key (REPOLENS_EMBED_API_KEY)")
                if r.status_code >= 500:
                    raise httpx.HTTPError(f"server error {r.status_code}")
                r.raise_for_status()
                return np.asarray(r.json()["embeddings"], dtype=np.float32)
            except httpx.TransportError as e:
                last = e
            except httpx.HTTPError as e:
                last = e
        raise RuntimeError(f"embedding service failed after 3 attempts: {last}")

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        out = [self._post(list(texts[i:i + self.batch])) for i in range(0, len(texts), self.batch)]
        arr = np.vstack(out)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        return arr / np.where(norms == 0, 1, norms)


def build_embedder(cfg: Config) -> Embedder:
    if cfg.embedder == "dummy":
        return DummyEmbedder(cfg.dummy_dim)
    if cfg.embedder == "unixcoder":
        return UniXcoderEmbedder(cfg.embed_model)
    if cfg.embedder == "remote":
        if not cfg.embed_url:
            raise RuntimeError("REPOLENS_EMBEDDER=remote needs REPOLENS_EMBED_URL")
        return RemoteEmbedder(cfg.embed_url, cfg.embed_api_key)
    raise ValueError(f"unknown embedder {cfg.embedder!r} (dummy | unixcoder | remote)")
