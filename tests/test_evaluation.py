import csv

from tests.test_retrieval import corpus
from thrive_v2.evaluation import compare_to_baseline, evaluate, load_golden, save_baseline
from thrive_v2.retrieval import Searcher


def golden(tmp_path, rows):
    p = tmp_path / "g.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["query", "kind", "expected", "n_exact", "source", "note"])
        w.writerows(rows)
    return load_golden(p)


ROWS = [
    ["pedestrian safety on roads", "positive", "Dangerous by Design", "", "t", ""],
    ["eviction and health", "exact", "Eviction", "", "t", ""],
    ["The Business of Childcare and Early Learning in Orange County", "shared", "Business of Childcare", "2", "t", ""],
    ["best pizza restaurant in Orlando", "negative", "", "", "t", ""],
    ["what is thrive", "about", "", "", "t", ""],
]


def test_evaluate_scores_all_kinds_and_self_titles(tmp_path):
    rep = evaluate(Searcher(corpus()), golden(tmp_path, ROWS))
    assert rep.metrics["recall_at_5"] == 1.0 and rep.metrics["exact_at_1"] == 1.0
    assert rep.metrics["shared_title_ok"] == 1.0 and rep.metrics["no_match_accuracy"] == 1.0
    assert rep.metrics["about_ok"] == 1.0 and rep.metrics["self_title_exact"] == 1.0
    assert rep.failures == []


def test_gate_passes_on_equal_and_fails_on_regression_or_shrink(tmp_path):
    g = golden(tmp_path, ROWS)
    rep = evaluate(Searcher(corpus()), g)
    base = tmp_path / "b.json"
    save_baseline(rep, base, "test", "lexical")
    import json
    data = json.loads(base.read_text())
    assert compare_to_baseline(rep, data, "lexical") == []
    assert compare_to_baseline(rep, data, "semantic")  # no baseline for that mode -> fails loudly

    # a broken search (drops the exact-match pin) must be caught by the gate
    class Broken(Searcher):
        def search(self, query, areas=None, k=5):
            res = super().search(query, areas, k)
            res.hits = [h for h in res.hits if not h.exact]
            if not res.hits and res.status == "ok":
                res.status = "no_match"
            return res
    worse = evaluate(Broken(corpus()), g)
    problems = compare_to_baseline(worse, data, "lexical")
    assert any("exact_at_1" in p or "self_title_exact" in p for p in problems)

    smaller = evaluate(Searcher(corpus()), g[:3])
    assert any("shrank" in p for p in compare_to_baseline(smaller, data, "lexical"))
