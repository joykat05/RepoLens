"""Command line: python -m repolens_rag <index|ask|retrieve|stats|eval|serve> ..."""
from __future__ import annotations

import argparse
import json
import sys

from .llm import LLMError
from .pipeline import RepoLensRAG


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="repolens_rag")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("index", help="index / incrementally re-index a local repo")
    s.add_argument("path")
    s.add_argument("--repo")
    s.add_argument("--full", action="store_true", help="drop everything and rebuild")

    for name in ("ask", "retrieve"):
        s = sub.add_parser(name)
        s.add_argument("repo")
        s.add_argument("question")
        s.add_argument("-k", "--top-k", type=int)
        s.add_argument("--json", action="store_true")

    s = sub.add_parser("stats")
    s.add_argument("repo")

    s = sub.add_parser("eval", help="Recall@5 / MRR over a JSON question set")
    s.add_argument("repo")
    s.add_argument("questions", help="JSON file: [{question, relevant: [file or file:symbol, ...]}]")

    s = sub.add_parser("bench", help="time the configured embedder on real chunks and project indexing time")
    s.add_argument("--path", help="folder to take sample chunks from (default: bundled sample repo)")
    s.add_argument("-n", type=int, default=32, help="chunks to time")

    sub.add_parser("llm-test", help="check the LLM settings: lists models your key can use and sends a test message")

    sub.add_parser("doctor", help="check the configured embedder / vector store / LLM actually work")

    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--host", default="127.0.0.1")

    a = p.parse_args(argv)

    if a.cmd == "serve":
        import uvicorn
        uvicorn.run("repolens_rag.api:app", host=a.host, port=a.port)
        return 0

    if a.cmd == "doctor":
        return _doctor()
    if a.cmd == "bench":
        return _bench(a.path, a.n)
    if a.cmd == "llm-test":
        return _llm_test()

    rag = RepoLensRAG()
    try:
        if a.cmd == "index":
            print(json.dumps(rag.index_repo(a.path, a.repo, a.full).to_dict(), indent=2))
        elif a.cmd == "ask":
            ans = rag.ask(a.repo, a.question, a.top_k)
            if a.json:
                print(json.dumps(ans.to_dict(), indent=2))
            else:
                print(ans.answer)
                print("\nSources:")
                for i, s in enumerate(ans.sources, 1):
                    print(f"  [{i}] {s.chunk.location}  {s.chunk.name or s.chunk.kind}  (score {s.score:.4f})")
                print(f"\n{ans.timings_ms}")
        elif a.cmd == "retrieve":
            hits = rag.retrieve(a.repo, a.question, a.top_k)
            if a.json:
                print(json.dumps([h.to_dict() for h in hits], indent=2))
            else:
                for i, h in enumerate(hits, 1):
                    print(f"[{i}] {h.chunk.location:<40} {h.chunk.name or h.chunk.kind:<28} "
                          f"score={h.score:.4f} dense#{h.dense_rank} bm25#{h.sparse_rank}")
        elif a.cmd == "stats":
            print(json.dumps(rag.stats(a.repo), indent=2))
        elif a.cmd == "eval":
            from .evaluation import evaluate, load_questions, format_report
            print(format_report(evaluate(rag, a.repo, load_questions(a.questions))))
    except (KeyError, FileNotFoundError) as e:
        print(f"error: {e.args[0] if e.args else e}", file=sys.stderr)
        return 1
    except LLMError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _llm_test() -> int:
    """Step-by-step check of the LLM settings; prints the provider's own error text if it fails."""
    from .config import Config
    from .llm import build_llm
    cfg = Config()
    print(f"REPOLENS_LLM       = {cfg.llm}")
    if cfg.llm != "openai_compatible":
        print("-> LLM is not configured: set REPOLENS_LLM=openai_compatible in .env (see SETUP.md Part C)")
        return 1
    print(f"REPOLENS_LLM_BASE_URL = {cfg.llm_base_url!r}")
    print(f"REPOLENS_LLM_MODEL    = {cfg.llm_model!r}")
    print(f"REPOLENS_LLM_API_KEY  = {'set, ' + str(len(cfg.llm_api_key)) + ' characters' if cfg.llm_api_key else 'MISSING'}")
    try:
        llm = build_llm(cfg)
    except RuntimeError as e:
        print(f"-> {e}")
        return 1
    ok = True
    print("\n[1/2] asking the provider which models this key can use ...")
    try:
        models = llm.list_models()
        shown = ", ".join(models[:30]) + (" ..." if len(models) > 30 else "")
        print(f"  {len(models)} models: {shown}")
        if cfg.llm_model in models:
            print(f"  OK   your model '{cfg.llm_model}' is in the list")
        else:
            ok = False
            print(f"  FAIL your model '{cfg.llm_model}' is NOT in the list - copy one of the names above into REPOLENS_LLM_MODEL")
    except LLMError as e:
        ok = False
        print(f"  FAIL {e}")
    print("\n[2/2] sending a test message ...")
    try:
        print(f"  OK   reply: {llm.chat([{'role': 'user', 'content': 'Reply with the single word: ok'}]).strip()[:80]!r}")
    except LLMError as e:
        ok = False
        print(f"  FAIL {e}")
    print("\nLLM RESULT: " + ("WORKS" if ok else "PROBLEM FOUND - see FAIL lines above"))
    return 0 if ok else 1


def _bench(path: str | None, n: int) -> int:
    """How long will indexing take on THIS machine with the configured embedder?"""
    import os
    import time
    from pathlib import Path
    from .chunker import chunk_file, discover_files, read_text
    from .config import Config
    from .embeddings import build_embedder
    from .index import embed_text
    cfg = Config()
    root = path or str(Path(__file__).resolve().parent.parent / "sample_repo" / "tinyshop")
    if not os.path.isdir(root):
        print("pass --path <some code folder>")
        return 1
    texts = []
    for rel in discover_files(root, cfg):
        src = read_text(os.path.join(root, rel))
        if src:
            texts += [embed_text(c) for c in chunk_file("bench", rel, src, cfg)]
    if not texts:
        print("no chunks found")
        return 1
    texts = (texts * (n // len(texts) + 1))[:n]
    t0 = time.perf_counter()
    emb = build_embedder(cfg)
    print(f"embedder={cfg.embedder} ({emb.name}) loaded in {time.perf_counter() - t0:.1f}s")
    emb.embed(texts[:2])                                   # warm-up (first call is slower)
    t0 = time.perf_counter()
    emb.embed(texts)
    per = (time.perf_counter() - t0) / len(texts)
    avg_chars = sum(len(t) for t in texts) / len(texts)
    print(f"timed {len(texts)} chunks (avg {avg_chars:.0f} chars): {per * 1000:.0f} ms per chunk")
    print("projected FIRST-time indexing (later syncs only re-embed changed files):")
    for label, chunks in (("small repo  (~30 files, ~300 chunks)", 300), ("medium repo (~150 files, ~2000 chunks)", 2000),
                          ("large repo  (500-file cap, ~6000 chunks)", 6000)):
        print(f"  {label}: {chunks * per / 60:.1f} min")
    return 0


def _chroma_probe(say) -> None:
    """Call ChromaDB one primitive at a time, announcing each BEFORE it runs. If the process dies
    (native crash) or hangs, the last printed line is the culprit."""
    import faulthandler
    import sys
    import tempfile
    faulthandler.enable()                       # native crash -> Python traceback on stderr
    say(f"  python {sys.version.split()[0]} on {sys.platform}")
    say("  . importing chromadb ...")
    import chromadb
    say(f"  . chromadb {chromadb.__version__} imported")
    d = tempfile.mkdtemp()
    say(f"  . creating PersistentClient in {d} ...")
    client = chromadb.PersistentClient(path=d)
    say("  . get_or_create_collection ...")
    col = client.get_or_create_collection("probe", metadata={"hnsw:space": "cosine"})
    say("  . upsert 2 vectors ...")
    col.upsert(ids=["a", "b"], embeddings=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    say("  . query ...")
    r = col.query(query_embeddings=[[1.0, 0.0, 0.0]], n_results=1)
    say(f"  . chromadb primitives all work (top hit {r['ids'][0][0]})")


def _doctor() -> int:
    """Three checks, each printed (and flushed) BEFORE it starts, so if the process ever dies
    silently you can see exactly which step it died in:
      1. vector store works on its own
      2. embedder loads and is really semantic (queries share no words with the code)
      3. vector store works while the embedder's model is loaded (this is how the real service runs)"""
    import tempfile
    import time
    import numpy as np
    from .config import Config
    from .embeddings import build_embedder
    from .vectorstore import build_vector_store

    def say(msg: str) -> None:
        print(msg, flush=True)

    cfg = Config()
    import platform
    from importlib import metadata

    def ver(pkg: str) -> str:
        try:
            return metadata.version(pkg)
        except metadata.PackageNotFoundError:
            return "not installed"
    say(f"python {platform.python_version()} on {platform.system()} | "
        + " | ".join(f"{p} {ver(p)}" for p in ("numpy", "chromadb", "torch", "transformers")))
    say(f"embedder={cfg.embedder} store={cfg.vector_store} llm={cfg.llm}")

    def store_check(vecs: np.ndarray, qvec: np.ndarray, label: str) -> bool:
        try:
            vs = build_vector_store(cfg.vector_store, tempfile.mkdtemp(), "doctor")
            ids = [f"d{i}" for i in range(len(vecs))]
            vs.add(ids, vecs)
            top = vs.search(qvec, 1)[0][0]
            ok = top == ids[0]
            say(f"  {'OK  ' if ok else 'FAIL'} vector store '{cfg.vector_store}' ({label}): top hit {top}, expected {ids[0]}")
            return ok
        except Exception as e:  # noqa: BLE001
            say(f"  FAIL vector store '{cfg.vector_store}' ({label}): {type(e).__name__}: {e}")
            return False

    say("[1/3] vector store on its own ...")
    if cfg.vector_store == "chroma":
        _chroma_probe(say)
    rng = np.random.default_rng(0)
    v = rng.normal(size=(5, 16)).astype(np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    ok1 = store_check(v, v[0], "toy vectors")

    say("[2/3] loading embedder (first run downloads the model; can take minutes) ...")
    t0 = time.perf_counter()
    emb = build_embedder(cfg)
    say(f"  loaded '{emb.name}' dim={emb.dim} in {time.perf_counter() - t0:.1f}s")
    code = {
        "sort":   "def bubble_sort(arr):\n    for i in range(len(arr)):\n        for j in range(len(arr)-i-1):\n            if arr[j] > arr[j+1]:\n                arr[j], arr[j+1] = arr[j+1], arr[j]\n    return arr",
        "http":   "def fetch_page(url):\n    resp = requests.get(url, timeout=10)\n    resp.raise_for_status()\n    return resp.text",
        "hash":   "def hash_password(pw, salt):\n    return hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, 100000)",
        "file":   "def read_lines(path):\n    with open(path) as f:\n        return f.read().splitlines()",
    }
    queries = {   # deliberately share no words with the code
        "arrange numbers from smallest to largest": "sort",
        "download a web document over the internet": "http",
        "protect a secret credential with a one-way digest": "hash",
        "load a text document from disk into memory": "file",
    }
    keys = list(code)
    cv = emb.embed([code[k] for k in keys])
    qv = emb.embed(list(queries))
    ok = 0
    for i, (q, want) in enumerate(queries.items()):
        sims = cv @ qv[i]
        got = keys[int(sims.argmax())]
        ok += got == want
        say(f"  {'PASS' if got == want else 'FAIL'}  \"{q}\" -> {got} (expected {want}, sim {sims.max():.2f})")
    say(f"  semantic check: {ok}/{len(queries)}")

    say("[3/3] vector store with the embedder loaded, using real vectors ...")
    ok3 = store_check(cv, cv[0], "real vectors")

    good = ok1 and ok3 and ok >= 3
    say("\nDOCTOR RESULT: " + ("ALL CHECKS PASSED" if good else "PROBLEMS FOUND - see FAIL lines above"))
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
