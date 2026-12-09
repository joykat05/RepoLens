from repolens_rag import RepoLensRAG


def test_initial_index(rag):
    s = rag.stats("tinyshop")
    assert s["files"] == 9 and s["chunks"] > 20
    assert s["chunks_by_language"]["python"] > 0


def test_reindex_unchanged_embeds_nothing(rag, repo_copy):
    st = rag.index_repo(str(repo_copy), "tinyshop")
    assert st.files_unchanged == 9 and st.chunks_embedded == 0
    assert st.files_added == st.files_modified == st.files_removed == 0


def test_modified_added_removed(rag, repo_copy):
    (repo_copy / "cart.py").write_text((repo_copy / "cart.py").read_text() + "\n\ndef clear_cart(user_id):\n    \"\"\"Empty the cart.\"\"\"\n    pass\n")
    (repo_copy / "new_mod.py").write_text("def brand_new_feature():\n    \"\"\"Sparkle.\"\"\"\n    return 1\n")
    (repo_copy / "orders.py").unlink()
    st = rag.index_repo(str(repo_copy), "tinyshop")
    assert (st.files_modified, st.files_added, st.files_removed, st.files_unchanged) == (1, 1, 1, 7)
    assert rag.retrieve("tinyshop", "clear_cart")[0].chunk.name == "clear_cart"
    assert rag.retrieve("tinyshop", "brand_new_feature")[0].chunk.name == "brand_new_feature"
    assert not any(h.chunk.file_path == "orders.py" for h in rag.retrieve("tinyshop", "place_order", top_k=20))
    # index consistency: every vector has a chunk, and vice versa
    idx = rag._index("tinyshop")
    assert len(idx.store) == len(idx.chunks) == len(idx.bm25)


def test_full_rebuild(rag, repo_copy):
    st = rag.index_repo(str(repo_copy), "tinyshop", full_rebuild=True)
    assert st.files_added == 9 and st.chunks_embedded == st.chunks_total


def test_persistence_across_instances(rag, cfg):
    fresh = RepoLensRAG(cfg)
    assert "tinyshop" in fresh.repos()
    assert fresh.retrieve("tinyshop", "How are passwords hashed?", top_k=1)[0].chunk.name == "hash_password"


def test_delete_repo(rag):
    rag.delete_repo("tinyshop")
    assert "tinyshop" not in rag.repos()


def test_missing_path(cfg):
    import pytest
    with pytest.raises(FileNotFoundError):
        RepoLensRAG(cfg).index_repo("/no/such/dir")


def test_file_cap(cfg, tmp_path):
    for i in range(10):
        (tmp_path / f"f{i}.py").write_text(f"def f{i}():\n    return {i}\n")
    cfg.max_files = 4
    st = RepoLensRAG(cfg).index_repo(str(tmp_path), "capped")
    assert st.files_total == 4


def test_skips_binary_and_vendor(cfg, tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("function evil(){}")
    (tmp_path / "blob.py").write_bytes(b"\x00\x01\x02binary")
    (tmp_path / "ok.py").write_text("def ok():\n    return 1\n")
    st = RepoLensRAG(cfg).index_repo(str(tmp_path), "skip")
    assert st.files_total == 1


def test_embedder_change_invalidates_stale_vectors(rag, cfg, repo_copy):
    from repolens_rag import Config
    cfg2 = Config(embedder="dummy", vector_store="memory", llm="dummy", data_dir=cfg.data_dir, dummy_dim=128)
    r2 = RepoLensRAG(cfg2)
    r2.embedder.name = "dummy-other"           # simulate different embedding model
    st = r2.index_repo(str(repo_copy), "tinyshop")
    assert st.chunks_embedded == st.chunks_total  # re-embedded everything
