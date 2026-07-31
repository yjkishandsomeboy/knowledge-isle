from dataclasses import dataclass
from math import log2
from typing import Protocol


@dataclass(frozen=True)
class EvaluationCase:
    case_id: str
    question: str
    relevant_ids: frozenset[str]


class RankedResult(Protocol):
    identifier: str


@dataclass(frozen=True)
class EvaluationMetrics:
    total: int
    recall_at_1: float
    recall_at_3: float
    recall_at_5: float
    precision_at_5: float
    hit_rate_at_5: float
    mrr: float
    ndcg_at_5: float


def evaluate_cases(
    cases: list[EvaluationCase],
    results: dict[str, list[RankedResult]],
) -> EvaluationMetrics:
    if not cases:
        return EvaluationMetrics(0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    recalls: dict[int, list[float]] = {1: [], 3: [], 5: []}
    precisions: list[float] = []
    hit_rates: list[float] = []
    reciprocal_ranks: list[float] = []
    normalized_discounted_gains: list[float] = []
    for case in cases:
        ranked_ids = list(dict.fromkeys(
            item.identifier for item in results.get(case.case_id, [])
        ))
        for cutoff in recalls:
            hits = len(set(ranked_ids[:cutoff]) & case.relevant_ids)
            recalls[cutoff].append(hits / len(case.relevant_ids) if case.relevant_ids else 0.0)
        hits_at_5 = sum(identifier in case.relevant_ids for identifier in ranked_ids[:5])
        precisions.append(hits_at_5 / 5)
        hit_rates.append(float(hits_at_5 > 0))
        reciprocal_ranks.append(
            next(
                (1 / index for index, identifier in enumerate(ranked_ids, 1)
                 if identifier in case.relevant_ids),
                0.0,
            )
        )
        discounted_gain = sum(
            1.0 / log2(rank + 1)
            for rank, identifier in enumerate(ranked_ids[:5], 1)
            if identifier in case.relevant_ids
        )
        ideal_hits = min(5, len(case.relevant_ids))
        ideal_gain = sum(1.0 / log2(rank + 1) for rank in range(1, ideal_hits + 1))
        normalized_discounted_gains.append(
            discounted_gain / ideal_gain if ideal_gain else 0.0
        )
    return EvaluationMetrics(
        total=len(cases),
        recall_at_1=sum(recalls[1]) / len(cases),
        recall_at_3=sum(recalls[3]) / len(cases),
        recall_at_5=sum(recalls[5]) / len(cases),
        precision_at_5=sum(precisions) / len(cases),
        hit_rate_at_5=sum(hit_rates) / len(cases),
        mrr=sum(reciprocal_ranks) / len(cases),
        ndcg_at_5=sum(normalized_discounted_gains) / len(cases),
    )


def check_quality_gate(
    metrics: EvaluationMetrics,
    *,
    min_cases: int,
    min_recall_at_5: float,
    min_mrr: float,
    min_ndcg_at_5: float,
) -> list[str]:
    checks = (
        ("total", float(metrics.total), float(min_cases)),
        ("recall_at_5", metrics.recall_at_5, min_recall_at_5),
        ("mrr", metrics.mrr, min_mrr),
        ("ndcg_at_5", metrics.ndcg_at_5, min_ndcg_at_5),
    )
    return [
        f"{name}={actual:.4f} is below required {minimum:.4f}"
        for name, actual, minimum in checks
        if actual < minimum
    ]
