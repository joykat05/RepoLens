"""Repository ingestion for POST /ingest: clone (or update) from GitHub, then index.

Runs in a single background worker so a long UniXcoder indexing job never blocks /query and
two jobs never fight over the embedder. Status is persisted to disk so it survives restarts.
"""
from __future__ import annotations

import base64
import json
import os
import re
import logging
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .github_api import GitHubClient, GitHubError
from .pipeline import RepoLensRAG, _safe

_URL = re.compile(r"github\.com[/:]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
_OWNER = re.compile(r"^[A-Za-z0-9_.-]+$")
_BRANCH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")


log = logging.getLogger("repolens")


class IngestError(Exception):
    """User-facing ingestion failure (bad input, clone failed, ...)."""


def parse_repo(url: str | None, owner: str | None, name: str | None) -> tuple[str, str]:
    if (not owner or not name) and url:
        m = _URL.search(url.strip())
        if m:
            owner, name = owner or m.group(1), name or m.group(2)
    if not owner or not name or not _OWNER.match(owner) or not _OWNER.match(name):
        raise IngestError("could not determine a valid GitHub owner/name from the request")
    return owner, name


class IngestManager:
    def __init__(self, rag: RepoLensRAG):
        self.rag = rag
        self.cfg = rag.cfg
        self._status_dir = os.path.join(self.cfg.data_dir, "status")
        self._clone_dir = os.path.join(self.cfg.data_dir, "clones")
        os.makedirs(self._status_dir, exist_ok=True)
        os.makedirs(self._clone_dir, exist_ok=True)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ingest")
        self._lock = threading.Lock()
        self._mem: dict[str, dict] = {}
        self._recover()

    # ---- status ----------------------------------------------------------- #
    def _path(self, repo_id: str) -> str:
        return os.path.join(self._status_dir, _safe(repo_id) + ".json")

    def _write(self, repo_id: str, **fields) -> dict:
        with self._lock:
            st = {**self._mem.get(repo_id, {}), **fields, "repo_id": repo_id, "updated_at": time.time()}
            self._mem[repo_id] = st
            tmp = self._path(repo_id) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(st, f)
            os.replace(tmp, self._path(repo_id))
            return st

    def _recover(self) -> None:
        """A job that was running when the process died can never finish -> mark failed."""
        for fn in os.listdir(self._status_dir):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(self._status_dir, fn), encoding="utf-8") as f:
                    st = json.load(f)
            except (OSError, ValueError):
                continue
            if st.get("status") == "indexing":
                st.update(status="failed", error="indexing was interrupted (service restarted); call /ingest again")
                with open(os.path.join(self._status_dir, fn), "w", encoding="utf-8") as f:
                    json.dump(st, f)
            self._mem[st["repo_id"]] = st

    def status(self, repo_id: str) -> dict | None:
        st = self._mem.get(repo_id)
        return dict(st) if st else None

    def forget(self, repo_id: str) -> None:
        self._mem.pop(repo_id, None)
        for p in (self._path(repo_id),):
            if os.path.exists(p):
                os.remove(p)
        shutil.rmtree(os.path.join(self._clone_dir, _safe(repo_id)), ignore_errors=True)

    # ---- submit / run ------------------------------------------------------ #
    def submit(self, repo_id: str, url: str | None, owner: str | None, name: str | None,
               branch: str | None) -> dict:
        owner, name = parse_repo(url, owner, name)          # raises IngestError -> 400
        if branch and not _BRANCH.match(branch):
            raise IngestError("invalid branch name")
        cur = self.status(repo_id)
        if cur and cur["status"] == "indexing":
            return cur                                       # idempotent: already running
        st = self._write(repo_id, status="indexing", error=None, owner=owner, name=name,
                         branch=branch, started_at=time.time())
        self._pool.submit(self._run, repo_id, owner, name, branch)
        return st

    def _run(self, repo_id: str, owner: str, name: str, branch: str | None) -> None:
        try:
            if self.cfg.fetch_mode == "git":
                path, sha, skipped = self._clone_or_update(repo_id, owner, name, branch), None, False
            else:
                path, sha, skipped = self._fetch_api(repo_id, owner, name, branch)
            if skipped:                                    # same commit as last time: nothing to do
                self._write(repo_id, status="ready", error=None, finished_at=time.time(), up_to_date=True)
                return
            stats = self.rag.index_repo(path, repo_id, commit_id=sha[:7] if sha else None)
            self._write(repo_id, status="ready", error=None, finished_at=time.time(), up_to_date=False,
                        commit_id=stats.commit_id, commit_sha=sha, files=stats.files_total,
                        chunks=stats.chunks_total, truncated=stats.files_total >= self.cfg.max_files,
                        last_sync=stats.to_dict())
        except (IngestError, GitHubError) as e:
            self._write(repo_id, status="failed", error=self._redact(str(e))[:500], finished_at=time.time())
        except Exception as e:  # noqa: BLE001 - anything must end as status=failed
            log.exception("ingest of %s failed", repo_id)      # full traceback in the service terminal
            self._write(repo_id, status="failed", error=self._redact(f"unexpected error: {e}")[:500],
                        finished_at=time.time())

    # ---- GitHub REST API ----------------------------------------------------- #
    def _fetch_api(self, repo_id: str, owner: str, name: str, branch: str | None):
        gh = GitHubClient(self.cfg)
        info = gh.repo_info(owner, name)
        ref = branch or info.get("default_branch") or "HEAD"
        sha = gh.latest_sha(owner, name, ref)
        dest = os.path.join(self._clone_dir, _safe(repo_id))
        prev = (self._mem.get(repo_id) or {}).get("commit_sha")
        if prev == sha and self.rag.has_repo(repo_id) and os.path.isdir(dest):
            return dest, sha, True
        gh.download(owner, name, sha, dest)
        return dest, sha, False

    # ---- git --------------------------------------------------------------- #
    def _redact(self, text: str) -> str:
        tok = self.cfg.github_token
        return text.replace(tok, "***") if tok else text

    def _git(self, args: list[str], cwd: str | None = None) -> str:
        """Run git. If a GITHUB_TOKEN is configured it is tried first (needed for private repos);
        if that fails (e.g. expired token on a *public* repo) we retry once anonymously."""
        try:
            return self._git_once(args, cwd, use_token=bool(self.cfg.github_token))
        except IngestError:
            if not self.cfg.github_token:
                raise
            return self._git_once(args, cwd, use_token=False)

    def _git_once(self, args: list[str], cwd: str | None, use_token: bool) -> str:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        if use_token:   # token goes in a header via env: never in the URL, never written to disk
            basic = base64.b64encode(f"x-access-token:{self.cfg.github_token}".encode()).decode()
            n = int(env.get("GIT_CONFIG_COUNT", "0") or 0)      # APPEND - don't clobber existing git env config
            env.update({"GIT_CONFIG_COUNT": str(n + 1),
                        f"GIT_CONFIG_KEY_{n}": "http.extraheader",
                        f"GIT_CONFIG_VALUE_{n}": f"Authorization: Basic {basic}"})
        try:
            r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True,
                               timeout=self.cfg.clone_timeout)
        except FileNotFoundError:
            raise IngestError("git is not installed on the RAG service machine")
        except subprocess.TimeoutExpired:
            raise IngestError("git timed out")
        if r.returncode != 0:
            out = (r.stderr or r.stdout).strip()
            msg = self._redact(out.splitlines()[-1]) if out else "git failed"
            if "could not read Username" in out or "not found" in out.lower():
                msg += " (repository not found, or it is private - set GITHUB_TOKEN for private repos)"
            raise IngestError(f"git {args[0]} failed: {msg}")
        return r.stdout

    def _clone_or_update(self, repo_id: str, owner: str, name: str, branch: str | None) -> str:
        dest = os.path.join(self._clone_dir, _safe(repo_id))
        remote = f"{self.cfg.git_base_url.rstrip('/')}/{owner}/{name}.git"
        if os.path.isdir(os.path.join(dest, ".git")):
            ref = branch or "HEAD"
            self._git(["fetch", "--depth", "1", "origin", ref], cwd=dest)
            self._git(["reset", "--hard", "FETCH_HEAD"], cwd=dest)
            self._git(["clean", "-fdq"], cwd=dest)
            return dest
        shutil.rmtree(dest, ignore_errors=True)
        args = ["clone", "--depth", "1", "--single-branch"]
        if branch:
            args += ["--branch", branch]
        self._git([*args, "--", remote, dest])
        return dest

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)