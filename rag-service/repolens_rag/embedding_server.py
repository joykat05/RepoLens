"""Shared embedding service (synopsis 4.1 step 3): hosts UniXcoder behind a tiny HTTP API so
that teammates / the backend do not each need torch + a 500 MB model.

Run it on any machine with enough RAM (a cloud VM, a GPU box, a teammate's PC):

    pip install -r requirements.txt torch transformers
    EMBED_SERVER_BACKEND=unixcoder EMBED_API_KEY=<secret> python -m repolens_rag.embedding_server

Then, in the RAG service's .env:
    REPOLENS_EMBEDDER=remote
    REPOLENS_EMBED_URL=http://<that-machine>:8100
    REPOLENS_EMBED_API_KEY=<secret>

API:  GET /health -> {status, model, dim}      POST /embed {"texts": [...]} -> {"embeddings": [[...]], "model", "dim"}
"""
from __future__ import annotations

import os
import threading

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Config
from .embeddings import DummyEmbedder, Embedder, UniXcoderEmbedder

MAX_TEXTS = 64


class EmbedReq(BaseModel):
    texts: list[str] = Field(..., min_length=1, max_length=MAX_TEXTS)


def create_app(embedder: Embedder, api_key: str = "") -> FastAPI:
    app = FastAPI(title="RepoLens embedding service", version="0.1.0")
    lock = threading.Lock()        # one batch at a time keeps memory use predictable

    def check(auth: str | None) -> None:
        if api_key and auth != f"Bearer {api_key}":
            raise HTTPException(401, "invalid or missing API key")

    @app.exception_handler(StarletteHTTPException)
    async def _h(_: Request, e: StarletteHTTPException):
        return JSONResponse({"error": str(e.detail)}, status_code=e.status_code)

    @app.exception_handler(RequestValidationError)
    async def _v(_: Request, e: RequestValidationError):
        return JSONResponse({"error": f"invalid request (1-{MAX_TEXTS} texts required)"}, status_code=400)

    @app.get("/health")
    def health():
        return {"status": "ok", "model": embedder.name, "dim": embedder.dim}

    @app.post("/embed")
    def embed(req: EmbedReq, authorization: str | None = Header(None)):
        check(authorization)
        with lock:
            vecs = embedder.embed(req.texts)
        return {"embeddings": vecs.tolist(), "model": embedder.name, "dim": embedder.dim}

    return app


def build() -> FastAPI:
    """Create the app from environment variables (loads the model - call only when serving)."""
    backend = os.environ.get("EMBED_SERVER_BACKEND", "unixcoder")
    cfg = Config()
    if backend == "dummy":
        emb: Embedder = DummyEmbedder(cfg.dummy_dim)
    elif backend == "unixcoder":
        emb = UniXcoderEmbedder(cfg.embed_model)
    else:
        raise SystemExit("EMBED_SERVER_BACKEND must be 'unixcoder' or 'dummy'")
    return create_app(emb, os.environ.get("EMBED_API_KEY", ""))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(build(), host=os.environ.get("EMBED_HOST", "0.0.0.0"), port=int(os.environ.get("EMBED_PORT", "8100")))
