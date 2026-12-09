"""API-mode ingestion against a mock GitHub REST server (api.github.com is not reachable from CI)."""
import io
import json
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from repolens_rag import Config, api
from conftest import SAMPLE

RID = "65f1c2a9b4d3e8a7c6b5a403"
SHA1 = "a" * 40
SHA2 = "b" * 40


def make_tar(extra=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for p in sorted(SAMPLE.rglob("*")):
            if p.is_file():
                tf.add(p, arcname=f"acme-shop-{SHA1[:7]}/{p.relative_to(SAMPLE).as_posix()}")
        for name, data in (extra or {}).items():
            ti = tarfile.TarInfo(name); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


class Mock(BaseHTTPRequestHandler):
    state = {}

    def log_message(self, *a): pass

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        st = Mock.state
        st.setdefault("calls", []).append(self.path)
        st.setdefault("auth", []).append(self.headers.get("Authorization"))
        if st.get("ratelimit"):
            return self._send(403, b'{"message":"rate limit"}', headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1999999999"})
        if st.get("reject_token") and self.headers.get("Authorization"):
            return self._send(401, b'{"message":"Bad credentials"}')
        parts = self.path.split("/")      # ['', 'repos', owner, name, ...]
        if parts[2:4] != ["acme", "shop"]:
            return self._send(404, b'{"message":"Not Found"}')
        if len(parts) == 4:
            return self._send(200, json.dumps({"default_branch": "trunk", "size": st.get("size", 100)}).encode())
        if parts[4] == "commits":
            st["ref_asked"] = parts[5]
            return self._send(200, st.get("sha", SHA1).encode(), "text/plain")
        if parts[4] == "tarball":
            return self._send(200, st.get("tar") or make_tar(), "application/x-gzip")
        self._send(404)


@pytest.fixture
def mock_github():
    Mock.state = {}
    srv = HTTPServer(("127.0.0.1", 0), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield Mock.state, f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def client(tmp_path, mock_github):
    state, url = mock_github
    cfg = Config(embedder="dummy", vector_store="memory", llm="dummy", data_dir=str(tmp_path / "svc"),
                 fetch_mode="api", github_api_url=url, github_token="")
    api.configure(cfg)
    c = TestClient(api.app)
    c.state, c.cfg = state, cfg
    return c


def go(client, **kw):
    body = {"repo_id": RID, "owner": "acme", "name": "shop"}
    body.update(kw)
    assert client.post("/ingest", json=body).status_code == 202
    for _ in range(300):
        st = client.get(f"/status/{RID}").json()
        if st["status"] != "indexing":
            return st
        time.sleep(0.05)
    raise AssertionError("timeout")


def tarball_calls(client):
    return [c for c in client.state["calls"] if "/tarball/" in c]


def test_ingest_via_api_end_to_end(client):
    st = go(client, branch=None)
    assert st["status"] == "ready" and st["files"] == 9 and st["commit_id"] == SHA1[:7]
    assert client.state["ref_asked"] == "trunk"                     # default branch discovered via API
    r = client.post("/query", json={"repo_id": RID, "question": "How are passwords hashed?"}).json()
    assert r["sources"][0]["path"] == "auth.py" and r["sources"][0]["lines"] == "15-19"


def test_explicit_branch_is_used(client):
    go(client, branch="dev")
    assert client.state["ref_asked"] == "dev"


def test_same_commit_is_not_downloaded_again(client):
    go(client)
    assert len(tarball_calls(client)) == 1
    st = go(client)
    assert st["status"] == "ready"
    assert len(tarball_calls(client)) == 1                          # skipped: commit unchanged
    assert api._ingest.status(RID)["up_to_date"] is True


def test_new_commit_downloads_and_reindexes_incrementally(client):
    go(client)
    client.state["sha"] = SHA2
    client.state["tar"] = make_tar({f"acme-shop-{SHA2[:7]}/new_file.py": b"def brand_new():\n    return 1\n"})
    st = go(client)
    assert st["commit_id"] == SHA2[:7] and st["files"] == 10
    sync = api._ingest.status(RID)["last_sync"]
    assert sync["files_added"] == 1 and sync["files_unchanged"] == 9
    assert len(tarball_calls(client)) == 2


def test_not_found(client):
    st = go(client, name="missing")
    assert st["status"] == "failed" and "not found" in st["error"]


def test_rate_limit_message(client):
    client.state["ratelimit"] = True
    st = go(client)
    assert st["status"] == "failed" and "rate limit" in st["error"] and "GITHUB_TOKEN" in st["error"]


def test_bad_token_falls_back_to_anonymous(client):
    client.cfg.github_token = "stale-token"
    client.state["reject_token"] = True
    st = go(client)
    assert st["status"] == "ready"
    assert any(a == "Bearer stale-token" for a in client.state["auth"]) and client.state["auth"][-1] is None


def test_token_is_sent_when_valid(client):
    client.cfg.github_token = "good"
    go(client)
    assert client.state["auth"][0] == "Bearer good"


def test_oversized_repo_refused(client):
    client.state["size"] = 10**9
    st = go(client)
    assert st["status"] == "failed" and "too large" in st["error"]


def test_malicious_tarball_cannot_escape(client, tmp_path):
    client.state["tar"] = make_tar({"x/../../evil.py": b"print(1)", "/abs/evil2.py": b"print(2)"})
    st = go(client)
    assert st["status"] == "ready"
    assert not list(tmp_path.rglob("evil.py"))                      # ../../ traversal member was dropped
    clone = tmp_path / "svc" / "clones" / RID
    for f in tmp_path.rglob("evil2.py"):                            # absolute-path member stays inside the clone dir
        assert clone in f.parents


def test_skips_junk_and_vendor_files(client):
    client.state["tar"] = make_tar({
        f"acme-shop-{SHA1[:7]}/node_modules/x.js": b"function bad(){}",
        f"acme-shop-{SHA1[:7]}/logo.png": b"\x89PNG",
        f"acme-shop-{SHA1[:7]}/.github/wf.yml": b"a: b",
    })
    st = go(client)
    assert st["files"] == 9


def test_not_a_tarball(client):
    client.state["tar"] = b"this is not gzip"
    st = go(client)
    assert st["status"] == "failed" and "tarball" in st["error"]


def test_github_unreachable(client):
    client.cfg.github_api_url = "http://127.0.0.1:1"
    api._ingest.cfg.github_api_url = "http://127.0.0.1:1"
    st = go(client)
    assert st["status"] == "failed" and "could not reach the GitHub API" in st["error"]
