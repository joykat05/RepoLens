"""HTTP service for the Node/Express backend (contract agreed with the backend teammate).

    python -m repolens_rag serve            # http://localhost:8000
    http://localhost:8000/docs              # interactive API docs

Endpoints
    POST   /ingest            {repo_id, url?, owner?, name?, branch?}  -> 202 {repo_id, status}
    GET    /status/{repo_id}  -> {repo_id, status: indexing|ready|failed, error, files, chunks, ...}
    POST   /query             {repo_id, question}  -> {answer, sources:[{path, lines, ...}]}
    GET    /health
    DELETE /repos/{repo_id}   remove index + clone
Dev/debug: POST /retrieve (no LLM), GET /repos, POST /index (local folder).

Every error is {"error": "<message>"} with a proper HTTP status.
"""
from __future__ import annotations

import logging
import threading
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Config
from .ingest import IngestError, IngestManager
from .llm import LLMError
from .pipeline import RepoLensRAG

log = logging.getLogger("repolens")
app = FastAPI(title="RepoLens RAG service", version="0.2.0")

_rag: RepoLensRAG
_ingest: IngestManager
_index_lock = threading.Lock()


def configure(cfg: Config | None = None) -> None:
    """(Re)build the service objects. Called at import; tests call it with their own Config."""
    global _rag, _ingest
    _rag = RepoLensRAG(cfg)
    _ingest = IngestManager(_rag)


configure()


# ---- error format: always {"error": "..."} ----------------------------------- #
@app.exception_handler(StarletteHTTPException)
async def _http_err(_: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def _validation_err(_: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(x) for x in first.get("loc", []) if x != "body")
    return JSONResponse({"error": f"invalid request: {where} {first.get('msg', '')}".strip()}, status_code=400)


@app.exception_handler(Exception)
async def _unhandled(_: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse({"error": "internal error in RAG service"}, status_code=500)


# ---- models ----------------------------------------------------------------- #
class IngestReq(BaseModel):
    repo_id: str = Field(..., min_length=1, max_length=128)
    url: Optional[str] = None
    owner: Optional[str] = None
    name: Optional[str] = None
    branch: Optional[str] = None


class QueryReq(BaseModel):
    repo_id: str = Field(..., min_length=1, validation_alias=AliasChoices("repo_id", "repo"))
    question: str = Field(..., min_length=1)
    top_k: Optional[int] = Field(None, ge=1, le=50)
    file_type: Optional[str] = None
    path_prefix: Optional[str] = None


class LocalIndexReq(BaseModel):
    path: str
    repo_id: Optional[str] = None
    full_rebuild: bool = False


# ---- helpers ---------------------------------------------------------------- #
def _require_queryable(repo_id: str) -> None:
    if _rag.has_repo(repo_id):
        return                       # a previous index exists -> keep serving it, even during re-sync
    st = _ingest.status(repo_id)
    if st and st["status"] == "indexing":
        raise HTTPException(409, "repository is still being indexed; poll GET /status/{repo_id}")
    if st and st["status"] == "failed":
        raise HTTPException(409, f"indexing failed: {st.get('error')}")
    raise HTTPException(404, f"repository {repo_id!r} not found; call POST /ingest first")


def _source(h) -> dict:
    c = h.chunk
    return {"path": c.file_path, "lines": f"{c.start_line}-{c.end_line}", "start_line": c.start_line,
            "end_line": c.end_line, "name": c.name, "kind": c.kind, "score": round(h.score, 6)}


# ---- endpoints -------------------------------------------------------------- #
@app.get("/", include_in_schema=False)
def root():
    return {"service": "RepoLens RAG", "status": "running", "docs": "/docs", "health": "/health"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    from fastapi import Response
    return Response(status_code=204)


@app.get("/health")
def health():
    return {"status": "ok", "embedder": _rag.embedder.name, "llm": _rag.llm.name,
            "vector_store": _rag.cfg.vector_store}


@app.post("/ingest", status_code=202)
def ingest(req: IngestReq):
    try:
        st = _ingest.submit(req.repo_id, req.url, req.owner, req.name, req.branch)
    except IngestError as e:
        raise HTTPException(400, str(e))
    return {"repo_id": req.repo_id, "status": st["status"]}


@app.get("/status/{repo_id}")
def status(repo_id: str):
    st = _ingest.status(repo_id)
    if st is None:
        if _rag.has_repo(repo_id):   # indexed some other way (CLI / dev endpoint)
            s = _rag.stats(repo_id)
            return {"repo_id": repo_id, "status": "ready", "error": None, "files": s["files"],
                    "chunks": s["chunks"], "commit_id": s["commit_id"]}
        raise HTTPException(404, f"repository {repo_id!r} not found")
    keep = ("repo_id", "status", "error", "files", "chunks", "commit_id", "truncated", "branch")
    return {k: st.get(k) for k in keep if k in st or k in ("status", "error")}


@app.post("/query")
def query(req: QueryReq):
    _require_queryable(req.repo_id)
    try:
        ans = _rag.ask(req.repo_id, req.question, req.top_k,
                       file_type=req.file_type, path_prefix=req.path_prefix)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0]))
    except LLMError as e:
        raise HTTPException(502, str(e))
    except Exception as e:  # noqa: BLE001
        import httpx
        if isinstance(e, httpx.HTTPError):
            raise HTTPException(502, f"LLM provider error: {type(e).__name__}")
        raise
    return {"answer": ans.answer, "sources": [_source(h) for h in ans.sources],
            "llm": ans.llm, "timings_ms": ans.timings_ms}


@app.post("/retrieve")
def retrieve(req: QueryReq):
    """Retrieval only (no LLM call) - for debugging and evaluation."""
    _require_queryable(req.repo_id)
    hits = _rag.retrieve(req.repo_id, req.question, req.top_k,
                         file_type=req.file_type, path_prefix=req.path_prefix)
    return {"question": req.question, "results": [h.to_dict() for h in hits]}


@app.get("/repos")
def repos():
    return {"repos": _rag.repos()}


@app.delete("/repos/{repo_id}")
def delete(repo_id: str):
    st = _ingest.status(repo_id)
    if st and st["status"] == "indexing":
        raise HTTPException(409, "repository is being indexed; try again when it finishes")
    if not _rag.has_repo(repo_id) and not st:
        raise HTTPException(404, f"repository {repo_id!r} not found")
    with _index_lock:
        if _rag.has_repo(repo_id):
            _rag.delete_repo(repo_id)
        _ingest.forget(repo_id)
    return {"deleted": repo_id}


@app.post("/index")
def index_local(req: LocalIndexReq):
    """Dev only: index a folder that already exists on this machine."""
    try:
        with _index_lock:
            return _rag.index_repo(req.path, req.repo_id, req.full_rebuild).to_dict()
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
