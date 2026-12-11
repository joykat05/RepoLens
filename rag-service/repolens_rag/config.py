"""Configuration. Every real component is selected here, so swapping a dummy for
the real thing (UniXcoder, ChromaDB, hosted LLM) is an env-var change, not a code change.

Environment variables (all optional):
    REPOLENS_EMBEDDER     dummy | unixcoder | remote   (default: dummy)
    REPOLENS_EMBED_URL / REPOLENS_EMBED_API_KEY        (for embedder=remote)
    REPOLENS_FETCH        api | git  how /ingest gets code (default: api = GitHub REST API)
    REPOLENS_VECTOR_STORE memory | chroma              (default: memory)
    REPOLENS_LLM          dummy | openai_compatible    (default: dummy)
    REPOLENS_DATA_DIR     where indexes are persisted  (default: ./.repolens_data)
    GITHUB_TOKEN          optional, only for cloning private repositories
    (every variable can also live in a .env file in the folder you start the service from)
    REPOLENS_TOP_K        chunks sent to the LLM       (default: 5)
    REPOLENS_CANDIDATES   candidates per retriever     (default: 20)
    REPOLENS_CHUNKS_PER_UNIT  max windows of one function/component sent to the LLM (default: 8)
    REPOLENS_RRF_K        reciprocal-rank-fusion const (default: 60)
    REPOLENS_DENSE_WEIGHT / REPOLENS_SPARSE_WEIGHT     (default: 1.0 / 1.0)

    # real embedder
    REPOLENS_EMBED_MODEL  HF model id                  (default: microsoft/unixcoder-base)
    # real LLM (any OpenAI-compatible endpoint: Groq, Gemini-compat, OpenRouter, ...)
    REPOLENS_LLM_BASE_URL, REPOLENS_LLM_API_KEY, REPOLENS_LLM_MODEL
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env reader (no dependency). Real environment variables win over the file."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_dotenv()


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Config:
    embedder: str = field(default_factory=lambda: _env("REPOLENS_EMBEDDER", "dummy"))
    vector_store: str = field(default_factory=lambda: _env("REPOLENS_VECTOR_STORE", "memory"))
    llm: str = field(default_factory=lambda: _env("REPOLENS_LLM", "dummy"))
    data_dir: str = field(default_factory=lambda: _env("REPOLENS_DATA_DIR", ".repolens_data"))

    top_k: int = field(default_factory=lambda: int(_env("REPOLENS_TOP_K", "5")))
    candidates: int = field(default_factory=lambda: int(_env("REPOLENS_CANDIDATES", "20")))
    chunks_per_unit: int = field(default_factory=lambda: int(_env("REPOLENS_CHUNKS_PER_UNIT", "8")))
    rrf_k: int = field(default_factory=lambda: int(_env("REPOLENS_RRF_K", "60")))
    dense_weight: float = field(default_factory=lambda: float(_env("REPOLENS_DENSE_WEIGHT", "1.0")))
    sparse_weight: float = field(default_factory=lambda: float(_env("REPOLENS_SPARSE_WEIGHT", "1.0")))

    embed_model: str = field(default_factory=lambda: _env("REPOLENS_EMBED_MODEL", "microsoft/unixcoder-base"))
    dummy_dim: int = 384

    llm_base_url: str = field(default_factory=lambda: _env("REPOLENS_LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: _env("REPOLENS_LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: _env("REPOLENS_LLM_MODEL", ""))

    # remote embedding service (REPOLENS_EMBEDDER=remote)
    embed_url: str = field(default_factory=lambda: _env("REPOLENS_EMBED_URL", ""))
    embed_api_key: str = field(default_factory=lambda: _env("REPOLENS_EMBED_API_KEY", ""))

    # repository ingestion (POST /ingest)
    fetch_mode: str = field(default_factory=lambda: _env("REPOLENS_FETCH", "api"))          # api | git
    github_api_url: str = field(default_factory=lambda: _env("REPOLENS_GITHUB_API_URL", "https://api.github.com"))
    max_repo_kb: int = 300_000          # refuse repos larger than ~300 MB (GitHub-reported size)
    max_extract_mb: int = 400           # zip-bomb guard while unpacking
    git_base_url: str = field(default_factory=lambda: _env("REPOLENS_GIT_BASE_URL", "https://github.com"))
    github_token: str = field(default_factory=lambda: _env("GITHUB_TOKEN", ""))   # only needed for private repos
    clone_timeout: int = 300

    # chunking
    max_chunk_lines: int = 60
    window_overlap: int = 8
    max_file_bytes: int = 300_000
    max_files: int = 500       # synopsis 4.4: prototype limit ~500 files