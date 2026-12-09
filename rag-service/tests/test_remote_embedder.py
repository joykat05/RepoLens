import threading
import time

import numpy as np
import pytest
import uvicorn

from repolens_rag import Config, RepoLensRAG
from repolens_rag.embedding_server import create_app
from repolens_rag.embeddings import DummyEmbedder, RemoteEmbedder, build_embedder
from conftest import SAMPLE


def serve(app):
    cfg = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(cfg)
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, f"http://127.0.0.1:{port}"


@pytest.fixture
def server():
    srv, url = serve(create_app(DummyEmbedder(384), api_key="s3cret"))
    yield url
    srv.should_exit = True


def test_remote_matches_local_vectors(server):
    r = RemoteEmbedder(server, "s3cret", batch=3)
    texts = [f"def f{i}(): return {i}" for i in range(7)]       # 7 texts, batch 3 -> 3 requests
    local = DummyEmbedder(384).embed(texts)
    assert r.name == "dummy-hash" and r.dim == 384
    assert np.allclose(r.embed(texts), local, atol=1e-5)
    assert r.embed([]).shape == (0, 384)


def test_wrong_key_is_clear_error(server):
    with pytest.raises(RuntimeError, match="API key"):
        RemoteEmbedder(server, "wrong").embed(["x"])


def test_unreachable_service_is_clear_error():
    with pytest.raises(RuntimeError, match="cannot reach the embedding service"):
        RemoteEmbedder("http://127.0.0.1:1")


def test_build_embedder_remote_needs_url():
    with pytest.raises(RuntimeError, match="REPOLENS_EMBED_URL"):
        build_embedder(Config(embedder="remote"))


def test_full_pipeline_through_remote_embedder(server, tmp_path):
    cfg = Config(embedder="remote", embed_url=server, embed_api_key="s3cret", vector_store="memory",
                 llm="dummy", data_dir=str(tmp_path / "d"))
    rag = RepoLensRAG(cfg)
    st = rag.index_repo(str(SAMPLE), "tinyshop")
    assert st.chunks_embedded > 20
    assert rag.retrieve("tinyshop", "How are passwords hashed?", top_k=1)[0].chunk.name == "hash_password"
