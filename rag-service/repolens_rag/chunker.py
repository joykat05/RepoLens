"""Code parsing and chunking (synopsis 4.1 step 2).

* Python      -> real AST: one chunk per function / method / class header + a module chunk.
* JS/TS/Java/Go/... -> regex declaration boundaries (lightweight, no tree-sitter dependency).
* Markdown    -> split on headings.
* Everything else (json, yaml, toml, txt, ...) -> overlapping line windows.

Oversized units are split into overlapping windows so no chunk blows past the
embedding model's context.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import subprocess
from pathlib import Path

from .config import Config
from .models import Chunk

LANGS = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".java": "java", ".go": "go",
    ".rs": "rust", ".c": "c", ".h": "c", ".cpp": "cpp", ".hpp": "cpp", ".cs": "csharp",
    ".rb": "ruby", ".php": "php", ".kt": "kotlin", ".swift": "swift",
    ".md": "markdown", ".rst": "markdown", ".txt": "text",
    ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".toml": "toml", ".ini": "config",
    ".sh": "shell", ".sql": "sql", ".html": "html", ".css": "css",
}
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build",
             ".idea", ".vscode", ".next", "target", ".repolens_data", ".pytest_cache"}
SKIP_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock"}

_DECL = re.compile(
    r"^\s{0,4}(?:export\s+)?(?:default\s+)?(?:public\s+|private\s+|protected\s+|static\s+|async\s+|final\s+)*"
    r"(?:function\*?|class|interface|func|fn|def|struct|enum|impl|type)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"|^\s{0,4}(?:export\s+)?(?:const|let|var)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_]\w*)\s*=>"
)
_MD_HEAD = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", errors="replace")).hexdigest()


def git_commit_id(repo_dir: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", repo_dir, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "local"


def discover_files(root: str, cfg: Config) -> list[str]:
    """Relative POSIX paths of indexable files, capped at cfg.max_files."""
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            if fn in SKIP_FILES:
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in LANGS and fn.lower() not in {"dockerfile", "makefile", "readme"}:
                continue
            full = os.path.join(dirpath, fn)
            try:
                if os.path.getsize(full) > cfg.max_file_bytes:
                    continue
            except OSError:
                continue
            found.append(Path(os.path.relpath(full, root)).as_posix())
            if len(found) >= cfg.max_files:
                return found
    return found


def read_text(path: str) -> str | None:
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return None
    if b"\x00" in raw[:4096]:
        return None  # binary
    return raw.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- #
def chunk_file(repo: str, rel_path: str, text: str, cfg: Config, commit_id: str = "local") -> list[Chunk]:
    ext = os.path.splitext(rel_path)[1].lower()
    lang = LANGS.get(ext, "text")
    fhash = sha1(text)
    lines = text.splitlines()
    if not any(l.strip() for l in lines):
        return []

    if lang == "python":
        units = _python_units(text, lines)
    elif lang == "markdown":
        units = _markdown_units(lines)
    elif lang in {"javascript", "typescript", "java", "go", "rust", "c", "cpp", "csharp",
                  "ruby", "php", "kotlin", "swift"}:
        units = _regex_units(lines)
    else:
        units = [("block", "", 1, len(lines))]

    chunks: list[Chunk] = []
    for kind, name, start, end in units:
        for s, e in _windows(start, end, cfg.max_chunk_lines, cfg.window_overlap):
            body = "\n".join(lines[s - 1:e])
            if not body.strip():
                continue
            cid = f"{rel_path}:{s}-{e}:{sha1(body)[:8]}"
            chunks.append(Chunk(
                id=cid, repo=repo, file_path=rel_path, file_type=lang, kind=kind, name=name,
                start_line=s, end_line=e, text=body, commit_id=commit_id, file_hash=fhash,
            ))
    return chunks


def _windows(start: int, end: int, size: int, overlap: int):
    if end - start + 1 <= size:
        yield start, end
        return
    s = start
    while s <= end:
        e = min(s + size - 1, end)
        yield s, e
        if e == end:
            break
        s = e - overlap + 1


# ---- Python ---------------------------------------------------------------- #
def _python_units(text: str, lines: list[str]):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [("block", "", 1, len(lines))]

    def span(node) -> tuple[int, int]:
        start = node.lineno
        if getattr(node, "decorator_list", None):
            start = min(d.lineno for d in node.decorator_list)
        return start, node.end_lineno or node.lineno

    units: list[tuple[str, str, int, int]] = []
    covered = [False] * (len(lines) + 2)

    def mark(s, e):
        for i in range(s, e + 1):
            covered[i] = True

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            s, e = span(node)
            units.append(("function", node.name, s, e))
            mark(s, e)
        elif isinstance(node, ast.ClassDef):
            s, e = span(node)
            methods = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if not methods or e - s + 1 <= 25:
                units.append(("class", node.name, s, e))
            else:
                first = min(span(m)[0] for m in methods)
                if first - 1 >= s:
                    units.append(("class", node.name, s, first - 1))   # header / attrs / docstring
                for m in methods:
                    ms, me = span(m)
                    units.append(("function", f"{node.name}.{m.name}", ms, me))
            mark(s, e)

    # leftover module-level code (imports, constants, scripts)
    i = 1
    while i <= len(lines):
        if covered[i] or not lines[i - 1].strip():
            i += 1
            continue
        j = i
        while j + 1 <= len(lines) and not covered[j + 1]:
            j += 1
        while j > i and not lines[j - 1].strip():
            j -= 1
        units.append(("module", "", i, j))
        i = j + 1
    units.sort(key=lambda u: u[2])
    return units


# ---- Markdown -------------------------------------------------------------- #
def _markdown_units(lines: list[str]):
    heads = [(i + 1, m.group(2)) for i, l in enumerate(lines) if (m := _MD_HEAD.match(l))]
    if not heads:
        return [("doc", "", 1, len(lines))]
    units = []
    if heads[0][0] > 1:
        units.append(("doc", "", 1, heads[0][0] - 1))
    for idx, (ln, title) in enumerate(heads):
        end = (heads[idx + 1][0] - 1) if idx + 1 < len(heads) else len(lines)
        units.append(("doc", title, ln, end))
    return units


# ---- Other code languages -------------------------------------------------- #
def _regex_units(lines: list[str]):
    marks = []
    for i, l in enumerate(lines):
        m = _DECL.match(l)
        if m:
            marks.append((i + 1, m.group(1) or m.group(2)))
    if not marks:
        return [("block", "", 1, len(lines))]
    units = []
    if marks[0][0] > 1 and any(l.strip() for l in lines[:marks[0][0] - 1]):
        units.append(("module", "", 1, marks[0][0] - 1))
    for idx, (ln, name) in enumerate(marks):
        end = (marks[idx + 1][0] - 1) if idx + 1 < len(marks) else len(lines)
        while end > ln and not lines[end - 1].strip():
            end -= 1
        units.append(("function", name, ln, end))
    return units
