from repolens_rag.context import select_context
from repolens_rag.models import Chunk, RetrievedChunk


def hit(path, name, s, e, score, kind="function"):
    text = "\n".join(f"{path}:L{i}" for i in range(s, e + 1))
    c = Chunk(id=f"{path}:{s}-{e}", repo="r", file_path=path, file_type="javascript", kind=kind,
              name=name, start_line=s, end_line=e, text=text)
    return RetrievedChunk(c, score, dense_rank=1)


def test_windows_of_one_function_merge_into_one_source():
    hits = [hit("Landing.jsx", "Landing", 53, 112, .9), hit("Landing.jsx", "Landing", 1, 60, .8),
            hit("Landing.jsx", "Landing", 105, 164, .7)]
    out = select_context(hits, max_units=5)
    assert len(out) == 1
    c = out[0].chunk
    assert (c.start_line, c.end_line) == (1, 164)
    lines = c.text.split("\n")
    assert len(lines) == 164 and lines[0] == "Landing.jsx:L1" and lines[-1] == "Landing.jsx:L164"
    assert lines == [f"Landing.jsx:L{i}" for i in range(1, 165)]      # no gaps, no duplicates
    assert out[0].score == .9


def test_other_units_are_not_crowded_out():
    hits = [hit("Landing.jsx", "Landing", i * 52 + 1, i * 52 + 60, 1 - i * .01) for i in range(6)]
    hits += [hit("Nav.jsx", "Nav", 1, 30, .1), hit("api.js", "get", 1, 10, .05)]
    out = select_context(hits, max_units=3, per_unit=2)
    assert [h.chunk.file_path for h in out] == ["Landing.jsx", "Nav.jsx", "api.js"]
    assert out[0].chunk.end_line == 112          # only 2 windows kept: 1-60 + 53-112


def test_non_touching_windows_stay_separate():
    out = select_context([hit("a.py", "f", 1, 10, .9), hit("a.py", "f", 40, 50, .8)], max_units=2)
    assert [(h.chunk.start_line, h.chunk.end_line) for h in out] == [(1, 10), (40, 50)]


def test_ask_returns_distinct_sources(rag):
    ans = rag.ask("tinyshop", "How are passwords hashed?", top_k=3)
    keys = [(s.chunk.file_path, s.chunk.name) for s in ans.sources]
    assert len(keys) == len(set(keys))