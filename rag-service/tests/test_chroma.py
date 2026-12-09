import shutil
import pytest

pytest.importorskip("chromadb")

from repolens_rag import Config, RepoLensRAG
from conftest import SAMPLE


def test_chroma_backend_end_to_end(tmp_path):
    cfg = Config(embedder="dummy", vector_store="chroma", llm="dummy", data_dir=str(tmp_path / "d"))
    src = tmp_path / "tinyshop"
    shutil.copytree(SAMPLE, src)
    rag = RepoLensRAG(cfg)
    st = rag.index_repo(str(src), "tinyshop")
    assert st.chunks_embedded == st.chunks_total > 20
    assert rag.retrieve("tinyshop", "How are passwords hashed?", top_k=1)[0].chunk.name == "hash_password"
    (src / "cart.py").write_text((src / "cart.py").read_text() + "\n\ndef zap_cart(u):\n    return u\n")
    st2 = rag.index_repo(str(src), "tinyshop")
    assert st2.files_modified == 1 and st2.files_unchanged == 8
    assert rag.retrieve("tinyshop", "zap_cart", top_k=1)[0].chunk.name == "zap_cart"
    # survives a restart
    again = RepoLensRAG(cfg)
    assert again.retrieve("tinyshop", "refund", top_k=1)[0].chunk.name == "refund"
