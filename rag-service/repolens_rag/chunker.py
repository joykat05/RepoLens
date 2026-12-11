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

# Bump this whenever the chunking logic changes: it is mixed into every file hash, so the next
# sync re-chunks and re-embeds all files even though their content did not change.
CHUNKER_VERSION = "2"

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
        units = _regex_units(lines, brace_lang=lang != "ruby")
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
_REGEX_PREV = set("(,=:[!&|?{};")


def _skip_regex(line: str, i: int) -> int:
    """`line[i]` is a '/' that starts a regex literal. Return the index after it
    (or i + 1 if it does not close on this line, i.e. it was a division sign)."""
    j, in_class = i + 1, False
    while j < len(line):
        c = line[j]
        if c == "\\":
            j += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            return j + 1
        j += 1
    return i + 1


def _bracket_depths(lines: list[str]) -> list[int]:
    """Bracket depth ({ ( [) at the END of every line. Strings, template literals, comments and
    regex literals are skipped, so brackets inside them do not count. Works for JS/TS/JSX and
    other C-style languages; it is a scanner, not a full parser."""
    depth, out = 0, []
    in_block = in_tpl = False
    prev = ""
    for line in lines:
        i, n, quote = 0, len(line), ""
        while i < n:
            ch = line[i]
            nxt = line[i + 1] if i + 1 < n else ""
            if in_block:
                if ch == "*" and nxt == "/":
                    in_block = False
                    i += 1
            elif in_tpl:
                if ch == "\\":
                    i += 1
                elif ch == "`":
                    in_tpl, prev = False, "`"
            elif quote:                       # a quote never continues past the end of its line
                if ch == "\\":
                    i += 1
                elif ch == quote:
                    quote, prev = "", ch
            elif ch == "/" and nxt == "/":
                break
            elif ch == "/" and nxt == "*":
                in_block = True
                i += 1
            elif ch in "\"'":
                quote = ch
            elif ch == "`":
                in_tpl = True
            elif ch == "/" and prev in _REGEX_PREV:
                i = _skip_regex(line, i) - 1
                prev = ")"
            else:
                if ch in "{([":
                    depth += 1
                elif ch in ")}]":
                    depth -= 1
                if not ch.isspace():
                    prev = ch
            i += 1
        out.append(depth)
    return out


def _decl_end(lines: list[str], after: list[int], s: int) -> int | None:
    """0-based index of the line where the declaration starting at line index `s` closes, or None."""
    base = after[s - 1] if s > 0 else 0
    opened = False
    for e in range(s, len(lines)):
        if after[e] > base:
            opened = True
        if after[e] <= base:
            text = lines[e].rstrip()
            if not opened and e - s < 3 and not text.endswith(";"):
                nxt = next((l.strip() for l in lines[e + 1:e + 3] if l.strip()), "")
                if text.endswith(("=>", "=")) or nxt.startswith("{"):
                    continue                  # body starts on the next line
            return e
    return None


def _brace_units(lines: list[str]):
    """Split by declaration AND by nesting: every line belongs to the innermost declaration that
    contains it. A big component with a handler inside gives
        App (header) | App.handleAnalyze | App (the JSX return ...)
    so a chunk is only named after a function if it really lies inside that function.
    Returns None if the brackets do not balance (then the caller falls back)."""
    after = _bracket_depths(lines)
    spans = []                                  # [start, end, name], 1-based inclusive
    for i, l in enumerate(lines):
        m = _DECL.match(l)
        if not m:
            continue
        e = _decl_end(lines, after, i)
        if e is None:
            return None
        spans.append([i + 1, e + 1, m.group(1) or m.group(2)])
    if not spans:
        return None

    owner: list[int | None] = [None] * (len(lines) + 2)
    stack: list[int] = []
    for idx, sp in enumerate(spans):            # spans are already sorted by start line
        while stack and spans[stack[-1]][1] < sp[0]:
            stack.pop()
        if stack:
            parent = spans[stack[-1]]
            if sp[1] > parent[1]:
                return None                     # overlapping, not nested -> scanner got confused
            sp[2] = f"{parent[2]}.{sp[2]}"
        stack.append(idx)
        for ln in range(sp[0], sp[1] + 1):      # inner spans come later, so they overwrite
            owner[ln] = idx

    units, ln = [], 1
    while ln <= len(lines):
        o, j = owner[ln], ln
        while j + 1 <= len(lines) and owner[j + 1] == o:
            j += 1
        s, e = ln, j
        while s < e and not lines[s - 1].strip():
            s += 1
        while e > s and not lines[e - 1].strip():
            e -= 1
        if lines[s - 1].strip():
            units.append(("module", "", s, e) if o is None else ("function", spans[o][2], s, e))
        ln = j + 1
    return units


def _regex_units(lines: list[str], brace_lang: bool = True):
    if brace_lang:
        units = _brace_units(lines)
        if units is not None:
            return units
    # fallback (non-brace languages, or brackets did not balance): cut at declaration starts only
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