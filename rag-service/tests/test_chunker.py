from repolens_rag import Config
from repolens_rag.chunker import chunk_file
from repolens_rag.textutil import tokenize, split_identifier

PY = '''"""mod"""
import os

X = 1


def top(a):
    """doc"""
    return a


class Big:
    """A class."""
    attr = 1

    def one(self):
        return 1

    def two(self):
        x = 1
        y = 2
        z = 3
        return x + y + z

    def three(self):
        return 3

    def four(self):
        a = 1
        b = 2
        c = 3
        d = 4
        return a

    def five(self):
        a = 1
        b = 2
        c = 3
        d = 4
        return a
'''


def test_split_identifier():
    assert split_identifier("getUserByID") == ["get", "user", "by", "id"]
    assert split_identifier("hash_password") == ["hash", "password"]


def test_tokenize_keeps_full_identifier_and_subwords():
    t = tokenize("hash_password(user)")
    assert "hash_password" in t and "hash" in t and "password" in t


def test_python_functions_and_methods_are_separate_chunks():
    chunks = chunk_file("r", "m.py", PY, Config())
    names = {c.name for c in chunks if c.name}
    assert {"top", "Big.one", "Big.two", "Big.three", "Big.four", "Big"} <= names
    top = next(c for c in chunks if c.name == "top")
    assert "return a" in top.text and top.kind == "function"
    assert any(c.kind == "module" and "import os" in c.text for c in chunks)


def test_line_ranges_are_accurate():
    lines = PY.splitlines()
    for c in chunk_file("r", "m.py", PY, Config()):
        assert c.text == "\n".join(lines[c.start_line - 1:c.end_line])


def test_markdown_split_by_heading():
    md = "# A\ntext\n## B\nmore\n"
    chunks = chunk_file("r", "R.md", md, Config())
    assert [c.name for c in chunks] == ["A", "B"]


def test_js_declarations():
    js = "const a = 1;\nfunction foo() {\n  return 1;\n}\nconst bar = async (x) => {\n  return x;\n};\n"
    names = [c.name for c in chunk_file("r", "x.js", js, Config()) if c.name]
    assert names == ["foo", "bar"]


def test_long_unit_is_windowed_with_overlap():
    body = "\n".join(f"line {i}" for i in range(200))
    chunks = chunk_file("r", "big.txt", body, Config(max_chunk_lines=50, window_overlap=5))
    assert len(chunks) >= 4
    assert all(c.end_line - c.start_line + 1 <= 50 for c in chunks)
    assert chunks[1].start_line == chunks[0].end_line - 5 + 1


def test_syntax_error_falls_back_to_block():
    chunks = chunk_file("r", "bad.py", "def (:\n  pass\n", Config())
    assert len(chunks) == 1 and chunks[0].kind == "block"


def test_empty_file_yields_nothing():
    assert chunk_file("r", "e.py", "\n\n", Config()) == []


JSX = '''import { useState } from "react";

function App() {
  const [u, setU] = useState("");
const handleAnalyze = async (e) => {
  if (!/^https:\\/\\/github\\.com\\/[^/]+\\/?$/.test(u)) {   // regex with // and [^/]
    return;
  }
  const t = `a ${u} {`;
};

  return (
    <div>
      <h1>Hero headline</h1>
      <p>Don't break on apostrophes {u}</p>
    </div>
  );
}

export default App;
'''


def test_jsx_nested_handler_and_component_body_are_named_correctly():
    chunks = chunk_file("r", "src/App.jsx", JSX, Config())
    by = {(c.name, c.start_line, c.end_line) for c in chunks}
    assert ("App.handleAnalyze", 5, 10) in by            # only the handler's own lines
    app = [c for c in chunks if c.name == "App"]
    assert any("Hero headline" in c.text for c in app)   # JSX return belongs to App, not the handler
    assert not any("Hero headline" in c.text for c in chunks if c.name == "App.handleAnalyze")


def test_long_jsx_component_windows_are_all_named_app():
    body = "\n".join(f"      <p>row {i}</p>" for i in range(200))
    src = f"function App() {{\n  const f = () => 1;\n  return (\n    <div>\n{body}\n    </div>\n  );\n}}\n"
    names = {c.name for c in chunk_file("r", "A.jsx", src, Config())}
    assert names == {"App", "App.f"}