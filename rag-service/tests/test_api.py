import time

import pytest
from fastapi.testclient import TestClient

from repolens_rag import api
from conftest import git

RID = "65f1c2a9b4d3e8a7c6b5a403"      # looks like a Mongo ObjectId


@pytest.fixture
def client(ingest_cfg):
    api.configure(ingest_cfg)
    return TestClient(api.app)


def wait_ready(client, rid, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = client.get(f"/status/{rid}").json()
        if st["status"] != "indexing":
            return st
        time.sleep(0.05)
    raise AssertionError("indexing did not finish")


def ingest(client, **kw):
    body = {"repo_id": RID, "url": "https://github.com/acme/shop", "owner": "acme", "name": "shop", "branch": "main"}
    body.update(kw)
    return client.post("/ingest", json=body)


def test_full_contract_flow(client):
    r = ingest(client)
    assert r.status_code == 202 and r.json() == {"repo_id": RID, "status": "indexing"}

    st = wait_ready(client, RID)
    assert st["status"] == "ready" and st["error"] is None
    assert st["files"] == 9 and st["chunks"] > 20 and st["commit_id"] != "local"

    r = client.post("/query", json={"repo_id": RID, "question": "How are passwords hashed?"})
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body["answer"], str) and body["answer"]
    top = body["sources"][0]
    assert top["path"] == "auth.py" and top["lines"] == "15-19"       # exactly the contract: path + "a-b"
    assert top["name"] == "hash_password"
    assert all({"path", "lines"} <= set(s) for s in body["sources"])


def test_owner_and_name_parsed_from_url_when_missing(client):
    assert ingest(client, owner=None, name=None, branch=None).status_code == 202
    assert wait_ready(client, RID)["status"] == "ready"


def test_reingest_is_incremental(client, remote):
    ingest(client); wait_ready(client, RID)
    (remote / "cart.py").write_text((remote / "cart.py").read_text() + "\n\ndef zap_cart(u):\n    return u\n")
    git(remote, "add", "-A"); git(remote, "commit", "-q", "-m", "more")
    ingest(client); st = wait_ready(client, RID)
    assert st["status"] == "ready"
    sync = api._ingest.status(RID)["last_sync"]
    assert (sync["files_modified"], sync["files_unchanged"]) == (1, 8)
    r = client.post("/query", json={"repo_id": RID, "question": "zap_cart"}).json()
    assert r["sources"][0]["name"] == "zap_cart"


def test_failed_clone_reports_failed_status_and_409_on_query(client):
    ingest(client, owner="acme", name="does-not-exist")
    st = wait_ready(client, RID)
    assert st["status"] == "failed" and "git clone failed" in st["error"]
    r = client.post("/query", json={"repo_id": RID, "question": "x"})
    assert r.status_code == 409 and "indexing failed" in r.json()["error"]


def test_bad_inputs_use_error_format(client):
    r = client.post("/ingest", json={"repo_id": RID, "url": "not a github url"})
    assert r.status_code == 400 and "error" in r.json()
    r = client.post("/ingest", json={"repo_id": RID, "owner": "a;rm -rf", "name": "b"})
    assert r.status_code == 400
    r = ingest(client, branch="--upload-pack=evil")
    assert r.status_code == 400
    r = client.post("/query", json={"question": "no repo id"})
    assert r.status_code == 400 and list(r.json()) == ["error"]
    r = client.post("/query", json={"repo_id": RID, "question": ""})
    assert r.status_code == 400


def test_unknown_repo(client):
    assert client.get("/status/nope").status_code == 404
    r = client.post("/query", json={"repo_id": "nope", "question": "x"})
    assert r.status_code == 404 and "POST /ingest" in r.json()["error"]
    assert client.delete("/repos/nope").status_code == 404


def test_query_while_first_index_running_is_409(client):
    api._ingest._write(RID, status="indexing")
    r = client.post("/query", json={"repo_id": RID, "question": "x"})
    assert r.status_code == 409 and "still being indexed" in r.json()["error"]


def test_status_survives_restart_and_interrupted_job_is_failed(ingest_cfg):
    api.configure(ingest_cfg)
    api._ingest._write(RID, status="indexing")
    api.configure(ingest_cfg)                       # "restart"
    st = TestClient(api.app).get(f"/status/{RID}").json()
    assert st["status"] == "failed" and "interrupted" in st["error"]


def test_delete(client):
    ingest(client); wait_ready(client, RID)
    assert client.delete(f"/repos/{RID}").json() == {"deleted": RID}
    assert client.get(f"/status/{RID}").status_code == 404


def test_two_repos_do_not_mix(client, remote, tmp_path):
    ingest(client); wait_ready(client, RID)
    other = "65f1c2a9b4d3e8a7c6b5a404"
    # second repo = same remote but we only index a sub-folder via dev endpoint
    solo = tmp_path / "solo"; solo.mkdir()
    (solo / "only.py").write_text('def only_here():\n    """unique"""\n    return 1\n')
    assert client.post("/index", json={"path": str(solo), "repo_id": other}).status_code == 200
    a = client.post("/query", json={"repo_id": other, "question": "hash password"}).json()
    assert all(s["path"] == "only.py" for s in a["sources"])
    b = client.post("/query", json={"repo_id": RID, "question": "only_here"}).json()
    assert all(s["path"] != "only.py" for s in b["sources"])


def test_llm_provider_failure_is_502(client, monkeypatch):
    import httpx
    ingest(client); wait_ready(client, RID)
    def boom(*a, **k): raise httpx.ConnectError("no network")
    monkeypatch.setattr(api._rag.llm, "generate", boom)
    r = client.post("/query", json={"repo_id": RID, "question": "x"})
    assert r.status_code == 502 and "LLM provider error" in r.json()["error"]


def test_dotenv_loader(tmp_path, monkeypatch):
    from repolens_rag.config import _load_dotenv
    (tmp_path / ".env").write_text('# c\nFOO_TEST_A="hello"\nFOO_TEST_B=world\n')
    monkeypatch.delenv("FOO_TEST_A", raising=False)
    monkeypatch.setenv("FOO_TEST_B", "kept")
    _load_dotenv(str(tmp_path / ".env"))
    import os
    assert os.environ["FOO_TEST_A"] == "hello" and os.environ["FOO_TEST_B"] == "kept"
    monkeypatch.delenv("FOO_TEST_A")


def test_git_token_does_not_clobber_existing_git_env_and_falls_back(ingest_cfg, monkeypatch):
    """Regression: our token header must be appended to GIT_CONFIG_*, and a bad token must not
    break cloning a public repo."""
    import subprocess
    from repolens_rag.ingest import IngestManager
    from repolens_rag.pipeline import RepoLensRAG
    ingest_cfg.github_token = "SECRET123"
    seen = []
    real = subprocess.run
    def spy(cmd, **kw):
        env = kw["env"]; seen.append(dict(env))
        if "GIT_CONFIG_KEY_1" in env and env["GIT_CONFIG_KEY_1"] == "http.extraheader":
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: auth failed for SECRET123")
        return real(cmd, **kw)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.autocrlf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "false")
    monkeypatch.setattr(subprocess, "run", spy)
    m = IngestManager(RepoLensRAG(ingest_cfg))
    m._git(["--version"])                                # token attempt fails -> anonymous retry succeeds
    first, second = seen
    assert first["GIT_CONFIG_COUNT"] == "2" and first["GIT_CONFIG_KEY_0"] == "core.autocrlf"
    assert first["GIT_CONFIG_KEY_1"] == "http.extraheader"
    assert second["GIT_CONFIG_COUNT"] == "1"
    with pytest.raises(Exception) as e:
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom SECRET123"))
        m._git(["clone"])
    assert "SECRET123" not in str(e.value)
