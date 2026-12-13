"""Fetch a repository through the GitHub REST API (no git needed).

Flow:  GET /repos/{o}/{r}                    -> exists? default branch? size?
       GET /repos/{o}/{r}/commits/{branch}   -> latest commit SHA (one tiny request)
       GET /repos/{o}/{r}/tarball/{sha}      -> whole repo in ONE download, unpacked safely

If the SHA equals what we indexed last time, nothing is downloaded at all.
"""
from __future__ import annotations

import os
import posixpath
import shutil
import tarfile
import tempfile
import time

import httpx

from .chunker import LANGS, SKIP_DIRS, SKIP_FILES
from .config import Config


class GitHubError(Exception):
    """User-facing GitHub/API failure (not found, rate limited, too large, ...)."""


def _swap_dir(staging: str, dest: str) -> None:
    """Put `staging` in place of `dest`. On Windows the old `dest` can be locked for a moment
    (antivirus, Explorer, an editor) and then rmtree/os.replace fail with 'WinError 5 Access is
    denied', so retry, and as a last resort copy the files over instead of renaming the folder."""
    for attempt in range(5):
        shutil.rmtree(dest, ignore_errors=True)
        try:
            os.replace(staging, dest)
            return
        except OSError:
            time.sleep(0.4 * (attempt + 1))
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(staging, dest, dirs_exist_ok=True)


class GitHubClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.base = cfg.github_api_url.rstrip("/")

    # ---- low level ---------------------------------------------------------- #
    def _headers(self, use_token: bool, accept: str = "application/vnd.github+json") -> dict:
        h = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "repolens-rag"}
        if use_token and self.cfg.github_token:
            h["Authorization"] = f"Bearer {self.cfg.github_token}"
        return h

    def _get(self, path: str, accept: str = "application/vnd.github+json", stream_to: str | None = None) -> httpx.Response:
        """GET with the token; if the token is rejected (401) retry anonymously so a stale token
        cannot break access to public repos."""
        tries = [True, False] if self.cfg.github_token else [False]
        for use_token in tries:
            try:
                with httpx.Client(timeout=60, follow_redirects=True) as c:
                    if stream_to:
                        with c.stream("GET", self.base + path, headers=self._headers(use_token, accept)) as r:
                            if r.status_code == 200:
                                self._save(r, stream_to)
                                return r
                            r.read()
                    else:
                        r = c.get(self.base + path, headers=self._headers(use_token, accept))
            except httpx.HTTPError as e:
                raise GitHubError(f"could not reach the GitHub API ({type(e).__name__})")
            if r.status_code == 401 and use_token and len(tries) > 1:
                continue
            return self._check(r)
        raise GitHubError("GitHub API request failed")  # pragma: no cover

    def _check(self, r: httpx.Response) -> httpx.Response:
        if r.status_code == 200:
            return r
        if r.status_code in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
            reset = r.headers.get("x-ratelimit-reset")
            when = time.strftime("%H:%M:%S", time.localtime(int(reset))) if reset and reset.isdigit() else "later"
            raise GitHubError(f"GitHub API rate limit exceeded (resets at {when}); set GITHUB_TOKEN to raise the limit")
        if r.status_code == 404:
            raise GitHubError("repository or branch not found, or it is private - set GITHUB_TOKEN for private repos")
        if r.status_code == 401:
            raise GitHubError("GitHub rejected the credentials (invalid GITHUB_TOKEN)")
        if r.status_code in (403, 451):
            raise GitHubError(f"GitHub refused access (HTTP {r.status_code})")
        raise GitHubError(f"GitHub API error (HTTP {r.status_code})")

    def _save(self, r: httpx.Response, dest: str) -> None:
        limit = self.cfg.max_repo_kb * 1024
        n = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes():
                n += len(chunk)
                if n > limit:
                    raise GitHubError("repository archive is too large to index")
                f.write(chunk)

    # ---- API calls ------------------------------------------------------------ #
    def repo_info(self, owner: str, name: str) -> dict:
        info = self._get(f"/repos/{owner}/{name}").json()
        if info.get("size", 0) > self.cfg.max_repo_kb:
            raise GitHubError(f"repository is too large ({info['size'] // 1024} MB; limit {self.cfg.max_repo_kb // 1024} MB)")
        return info

    def latest_sha(self, owner: str, name: str, ref: str) -> str:
        r = self._get(f"/repos/{owner}/{name}/commits/{ref}", accept="application/vnd.github.sha")
        sha = r.text.strip()
        if not sha or len(sha) < 7:
            raise GitHubError("could not resolve the latest commit")
        return sha

    def download(self, owner: str, name: str, sha: str, dest: str) -> int:
        """Download + safely unpack the tarball of commit `sha` into `dest` (replaced atomically).
        Returns number of files extracted."""
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with tempfile.TemporaryDirectory(dir=os.path.dirname(dest)) as tmp:
            archive = os.path.join(tmp, "repo.tar.gz")
            self._get(f"/repos/{owner}/{name}/tarball/{sha}", stream_to=archive)
            staging = os.path.join(tmp, "out")
            os.makedirs(staging)
            n = self._extract(archive, staging)
            _swap_dir(staging, dest)
        return n

    def _extract(self, archive: str, out_dir: str) -> int:
        root = os.path.realpath(out_dir)
        budget = self.cfg.max_extract_mb * 1024 * 1024
        count = 0
        try:
            tf = tarfile.open(archive, "r:gz")
        except (tarfile.TarError, OSError):
            raise GitHubError("downloaded archive was not a valid tarball")
        with tf:
            for m in tf:
                parts = m.name.split("/", 1)
                if len(parts) < 2 or not m.isfile():          # skip dirs, symlinks, devices, top folder
                    continue
                rel = posixpath.normpath(parts[1])
                if rel.startswith("..") or posixpath.isabs(rel) or rel == ".":
                    continue                                   # path traversal attempt
                segs = rel.split("/")
                if any(s in SKIP_DIRS or s.startswith(".") for s in segs[:-1]):
                    continue
                fn = segs[-1]
                ext = os.path.splitext(fn)[1].lower()
                if fn in SKIP_FILES or m.size > self.cfg.max_file_bytes:
                    continue
                if ext not in LANGS and fn.lower() not in {"dockerfile", "makefile", "readme"}:
                    continue                                   # only keep what we could index
                budget -= m.size
                if budget < 0:
                    raise GitHubError("repository expands to too much data to index")
                target = os.path.realpath(os.path.join(root, *segs))
                if not target.startswith(root + os.sep):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(m)
                if src is None:
                    continue
                with src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                count += 1
        return count