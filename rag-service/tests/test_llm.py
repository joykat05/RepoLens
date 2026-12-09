import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from repolens_rag import Config, api
from repolens_rag.cli import main
from repolens_rag.llm import LLMError, OpenAICompatibleLLM
from conftest import SAMPLE

KEY = "gsk_SECRETKEY123"


class Provider(BaseHTTPRequestHandler):
    models = ["llama-3.3-70b-versatile", "openai/gpt-oss-20b"]
    mode = "ok"

    def log_message(self, *a): pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self._json(401, {"error": {"message": f"Invalid API Key {KEY}"}})
        self._json(200, {"data": [{"id": m} for m in Provider.models]})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n))
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self._json(401, {"error": {"message": "Invalid API Key"}})
        if req["model"] not in Provider.models:
            return self._json(404, {"error": {"message": f"The model `{req['model']}` does not exist or you do not have access to it.", "code": "model_not_found"}})
        if Provider.mode == "429":
            return self._json(429, {"error": {"message": "Rate limit reached"}})
        if Provider.mode == "weird":
            return self._json(200, {"nope": 1})
        self._json(200, {"choices": [{"message": {"content": "ok - answer [1]"}}]})


@pytest.fixture
def provider():
    Provider.mode = "ok"
    srv = HTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/openai/v1".replace("/openai/v1", "")
    srv.shutdown()


def llm(url, model="llama-3.3-70b-versatile", key=KEY):
    return OpenAICompatibleLLM(url, key, model)


def test_works(provider):
    assert llm(provider).chat([{"role": "user", "content": "hi"}]).startswith("ok")
    assert "openai/gpt-oss-20b" in llm(provider).list_models()


def test_404_shows_provider_message_and_hint(provider):
    with pytest.raises(LLMError) as e:
        llm(provider, model="llama3-70b-8192").chat([])
    msg = str(e.value)
    assert "HTTP 404" in msg and "does not exist" in msg and "llm-test" in msg


def test_401_and_key_never_leaks(provider):
    with pytest.raises(LLMError) as e:
        llm(provider, key="wrong").list_models()
    assert "HTTP 401" in str(e.value) and "API key" in str(e.value)
    # provider echoing OUR key back must be redacted
    Provider.models = ["m"]
    try:
        class Echo(OpenAICompatibleLLM):
            pass
        bad = llm(provider, key=KEY)
        bad.api_key = KEY
        assert bad._redact(f"oops {KEY}") == "oops ***"
    finally:
        Provider.models = ["llama-3.3-70b-versatile", "openai/gpt-oss-20b"]


def test_429_and_weird_response(provider):
    Provider.mode = "429"
    with pytest.raises(LLMError, match="rate limit"):
        llm(provider).chat([])
    Provider.mode = "weird"
    with pytest.raises(LLMError, match="unexpected response"):
        llm(provider).chat([])


def test_unreachable():
    with pytest.raises(LLMError, match="could not reach"):
        llm("http://127.0.0.1:1").chat([])


def test_api_returns_502_with_provider_message(provider, tmp_path, monkeypatch):
    import shutil
    cfg = Config(embedder="dummy", vector_store="memory", llm="dummy", data_dir=str(tmp_path / "d"))
    api.configure(cfg)
    api._rag.index_repo(str(SAMPLE), "r1")
    api._rag.llm = llm(provider, model="retired-model")
    r = TestClient(api.app).post("/query", json={"repo_id": "r1", "question": "x"})
    assert r.status_code == 502
    assert "HTTP 404" in r.json()["error"] and "retired-model" in r.json()["error"]


def test_llm_test_command_reports_bad_model(provider, monkeypatch, capsys):
    monkeypatch.setenv("REPOLENS_LLM", "openai_compatible")
    monkeypatch.setenv("REPOLENS_LLM_BASE_URL", provider)
    monkeypatch.setenv("REPOLENS_LLM_API_KEY", KEY)
    monkeypatch.setenv("REPOLENS_LLM_MODEL", "old-model")
    assert main(["llm-test"]) == 1
    out = capsys.readouterr().out
    assert "NOT in the list" in out and "llama-3.3-70b-versatile" in out and KEY not in out
    assert "PROBLEM FOUND" in out


def test_llm_test_command_success(provider, monkeypatch, capsys):
    monkeypatch.setenv("REPOLENS_LLM", "openai_compatible")
    monkeypatch.setenv("REPOLENS_LLM_BASE_URL", provider)
    monkeypatch.setenv("REPOLENS_LLM_API_KEY", KEY)
    monkeypatch.setenv("REPOLENS_LLM_MODEL", "llama-3.3-70b-versatile")
    assert main(["llm-test"]) == 0
    assert "WORKS" in capsys.readouterr().out
