from types import SimpleNamespace

from knowledge_isle_api.services.evaluation import (
    EvaluationCase,
    check_quality_gate,
    evaluate_cases,
)


def test_evaluation_metrics_are_reproducible() -> None:
    cases = [EvaluationCase("case-1", "question", frozenset({"b", "c"}))]
    metrics = evaluate_cases(
        cases,
        {
            "case-1": [
                SimpleNamespace(identifier="a"),
                SimpleNamespace(identifier="b"),
                SimpleNamespace(identifier="b"),
            ]
        },
    )

    assert metrics.recall_at_1 == 0.0
    assert metrics.recall_at_3 == 0.5
    assert metrics.precision_at_5 == 0.2
    assert metrics.hit_rate_at_5 == 1.0
    assert metrics.mrr == 0.5
    assert 0.0 < metrics.ndcg_at_5 < 1.0


def test_quality_gate_reports_each_failed_threshold() -> None:
    metrics = evaluate_cases(
        [EvaluationCase("case-1", "question", frozenset({"expected"}))],
        {"case-1": []},
    )

    failures = check_quality_gate(
        metrics,
        min_cases=10,
        min_recall_at_5=0.8,
        min_mrr=0.6,
        min_ndcg_at_5=0.7,
    )

    assert len(failures) == 4
    assert failures[0].startswith("total")
