from repolens_rag.bm25 import BM25Index
from repolens_rag.embeddings import DummyEmbedder
from repolens_rag.vectorstore import MemoryVectorStore


def test_bm25_ranks_exact_identifier_first():
    b = BM25Index()
    b.add("a", "def hash_password(pw): pbkdf2")
    b.add("b", "def add_to_cart(item): stock")
    b.add("c", "def validate_email(e): regex")
    assert b.search("hash_password")[0][0] == "a"
    assert b.search("hash the password")[0][0] == "a"      # sub-word match


def test_bm25_remove_and_update():
    b = BM25Index()
    b.add("a", "alpha beta")
    b.add("b", "beta gamma")
    b.remove("a")
    assert [d for d, _ in b.search("alpha")] == []
    b.add("b", "delta")
    assert b.search("gamma") == []
    assert len(b) == 1


def test_dummy_embedder_is_deterministic_and_normalised():
    e = DummyEmbedder(128)
    a, b = e.embed(["hash password"]), e.embed(["hash password"])
    assert (a == b).all()
    assert abs(float((a[0] ** 2).sum()) - 1.0) < 1e-5


def test_vector_store_roundtrip(tmp_path):
    e = DummyEmbedder(64)
    p = str(tmp_path / "v.npz")
    s = MemoryVectorStore(p)
    s.add(["x", "y"], e.embed(["parse json config", "send email smtp"]))
    s.save()
    s2 = MemoryVectorStore(p)
    assert len(s2) == 2
    assert s2.search(e.embed(["parse json"])[0], 1)[0][0] == "x"
    s2.delete(["x"])
    assert len(s2) == 1


def test_hybrid_finds_password_hashing(rag):
    hits = rag.retrieve("tinyshop", "How are passwords hashed?", top_k=3)
    assert hits[0].chunk.name == "hash_password"


def test_hybrid_scores_expose_both_ranks(rag):
    hits = rag.retrieve("tinyshop", "hash_password")
    top = hits[0]
    assert top.dense_rank is not None and top.sparse_rank is not None


def test_filters(rag):
    js = rag.retrieve("tinyshop", "login", file_type="javascript")
    assert js and all(h.chunk.file_type == "javascript" for h in js)
    sub = rag.retrieve("tinyshop", "email", path_prefix="utils/")
    assert sub and all(h.chunk.file_path.startswith("utils/") for h in sub)


def test_unknown_repo_raises(cfg):
    import pytest
    from repolens_rag import RepoLensRAG
    with pytest.raises(KeyError):
        RepoLensRAG(cfg).ask("nope", "anything")


def test_no_match_gives_graceful_answer(rag):
    ans = rag.ask("tinyshop", "zzzzqqqq xxxxyyyy", top_k=3)
    assert ans.answer and isinstance(ans.sources, list)
