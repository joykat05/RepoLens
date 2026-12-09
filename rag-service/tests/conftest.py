import shutil
from pathlib import Path

import pytest

from repolens_rag import Config, RepoLensRAG

SAMPLE = Path(__file__).resolve().parent.parent / "sample_repo" / "tinyshop"


@pytest.fixture
def cfg(tmp_path):
    return Config(embedder="dummy", vector_store="memory", llm="dummy", data_dir=str(tmp_path / "data"))


@pytest.fixture
def repo_copy(tmp_path):
    dst = tmp_path / "tinyshop"
    shutil.copytree(SAMPLE, dst)
    return dst


@pytest.fixture
def rag(cfg, repo_copy):
    r = RepoLensRAG(cfg)
    r.index_repo(str(repo_copy), "tinyshop")
    return r


import subprocess


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, check=True,
                   capture_output=True)


@pytest.fixture
def remote(tmp_path):
    """A local git repo standing in for github.com/acme/shop (served through file://)."""
    base = tmp_path / "remote"
    repo = base / "acme" / "shop.git"
    shutil.copytree(SAMPLE, repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


@pytest.fixture
def ingest_cfg(tmp_path, remote):
    return Config(embedder="dummy", vector_store="memory", llm="dummy",
                  data_dir=str(tmp_path / "svc"), git_base_url=f"file://{remote.parent.parent}",
                  fetch_mode="git", github_token="")
