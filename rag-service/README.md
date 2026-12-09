# RepoLens – RAG module

> **Step-by-step setup (dummy → real UniXcoder + ChromaDB): see [SETUP.md](SETUP.md).**
> **Team members / backend integration: see [TEAMMATES.md](TEAMMATES.md).**

The retrieval-augmented-generation core of RepoLens: chunk a repository, index it
(dense vectors + BM25), retrieve with hybrid search, and generate a cited answer.

Every component that other team members haven't delivered yet has a **dummy** that works
offline, so the whole thing runs today. Each dummy is replaced by the real component with
an environment variable – no code changes.

```
 ingestion module                       RAG module (this repo)                        backend / UI
 ───────────────  local checkout ─►  chunk ─► embed ─► ChromaDB/numpy   ◄─ /query ─  Express
 (git clone)                                  └─────► BM25                              React
                                      question ─► dense + BM25 ─► RRF fuse ─► LLM ─► answer + sources
```

## Quick start

```bash
pip install -r requirements.txt
python -m repolens_rag index sample_repo/tinyshop
python -m repolens_rag ask tinyshop "How are passwords hashed?"
python -m repolens_rag eval tinyshop sample_repo/tinyshop_questions.json   # Recall@5 / MRR
python -m pytest                                                            # 61 tests
python -m repolens_rag doctor                                               # is the embedder really semantic?
python -m repolens_rag bench                                                # how slow is indexing on this machine?
python -m repolens_rag serve                                                # HTTP service on :8000 for Express
```

## What's real and what's dummy

| Synopsis component | Status here | Switch to the real one |
|---|---|---|
| Code parsing & chunking | **Real** – Python AST, regex for JS/TS/Java/Go…, headings for Markdown | – |
| BM25 keyword search | **Real** – own implementation, code-aware tokenizer (`hash_password` ⇒ `hash`, `password`) | – |
| Hybrid fusion | **Real** – Reciprocal Rank Fusion | – |
| Incremental indexing | **Real** – per-file hash; only added/changed files re-embedded, deleted files purged | – |
| Evaluation | **Real** – Recall@5, MRR, per-mode ablation (dense / BM25 / hybrid) | – |
| Embeddings (UniXcoder) | **Dummy** – deterministic hashing embedder, no download | `REPOLENS_EMBEDDER=unixcoder` (needs `torch transformers`) |
| Vector DB (ChromaDB) | numpy in-memory + disk (same interface) | `REPOLENS_VECTOR_STORE=chroma` (needs `chromadb`) |
| Hosted LLM | **Dummy** – extractive answer with `[n]` citations, no network | `REPOLENS_LLM=openai_compatible` + `REPOLENS_LLM_BASE_URL/_API_KEY/_MODEL` |
| Repository ingestion | **Real** – GitHub REST API (one tarball download, skipped if commit unchanged); `REPOLENS_FETCH=git` for git CLI | `POST /ingest` clones from GitHub itself (git CLI) – no separate ingestion step needed |
| Shared embedding service | **Real** – `embedding_server.py` hosts UniXcoder; client via `REPOLENS_EMBEDDER=remote` | see SETUP.md Part E |

The dummy embedder is *not* semantic – it matches on identifier sub-words and character
trigrams. So the numbers from `eval` demonstrate that the pipeline works, **not** the final
retrieval quality. Re-run `eval` after switching to UniXcoder for the figures that belong in
your report.

## HTTP API (what the backend calls)

Full contract and test steps: **SETUP.md → Part D**. Summary:
`POST /ingest` (clone + index in background) · `GET /status/{repo_id}` · `POST /query` → `{answer, sources:[{path, lines}]}` ·
errors are always `{"error": "..."}`. Port 8000. Interactive docs at `/docs`.

## Layout

```
repolens_rag/
  chunker.py      parsing + chunking, file discovery
  embeddings.py   DummyEmbedder · UniXcoderEmbedder · RemoteEmbedder
  bm25.py         incremental Okapi BM25
  vectorstore.py  MemoryVectorStore · ChromaVectorStore
  index.py        per-repo index, persistence, incremental sync
  retriever.py    hybrid search + RRF
  llm.py          DummyLLM · OpenAICompatibleLLM · prompt builder
  pipeline.py     RepoLensRAG (index_repo / retrieve / ask)
  api.py  cli.py  evaluation.py  config.py  models.py  textutil.py
sample_repo/      dummy repo (Python + JS + Markdown + YAML) and 12 eval questions
tests/            61 tests
```

## Notes for later

* Prototype cap is 500 files (`Config.max_files`), matching synopsis §4.4.
* Index data is saved under `.repolens_data/` (override with `REPOLENS_DATA_DIR`). Switching
  embedder invalidates the stored vectors automatically.
* `commit_id` is read from `git rev-parse` when the folder is a git checkout, else `"local"`.
* Not implemented (outside the RAG core): structure analyzer, debugging/documentation/security
  extensions, the GitHub REST metadata fetch, and the shared embedding service itself.
