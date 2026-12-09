from pathlib import Path

from repolens_rag.evaluation import evaluate, format_report, load_questions

Q = Path(__file__).resolve().parent.parent / "sample_repo" / "tinyshop_questions.json"


def test_hybrid_is_at_least_as_good_as_either_alone(rag):
    res = {r.mode: r for r in evaluate(rag, "tinyshop", load_questions(str(Q)))}
    assert res["hybrid"].recall_at_5 >= 0.9
    assert res["hybrid"].recall_at_5 >= max(res["dense"].recall_at_5, res["sparse"].recall_at_5) - 1e-9
    assert "Recall@5" in format_report(list(res.values()))
