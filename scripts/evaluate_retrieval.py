import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from knowledge_isle_api.services.evaluation import (
    EvaluationCase,
    check_quality_gate,
    evaluate_cases,
)
from knowledge_isle_api.services.retrieval import _lexical_search


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the offline lexical retrieval baseline")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path(__file__).parents[1] / "evals" / "retrieval.jsonl",
    )
    parser.add_argument("--min-cases", type=int, default=0)
    parser.add_argument("--min-recall-at-5", type=float, default=0.0)
    parser.add_argument("--min-mrr", type=float, default=0.0)
    parser.add_argument("--min-ndcg-at-5", type=float, default=0.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cases: list[EvaluationCase] = []
    ranked: dict[str, list[SimpleNamespace]] = {}
    for line in args.dataset.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        documents = [
            SimpleNamespace(
                id=document["id"],
                original_filename=document["filename"],
                extracted_text=document["text"],
            )
            for document in record["documents"]
        ]
        results = _lexical_search([(document, None) for document in documents], record["question"])
        ranked[record["id"]] = [SimpleNamespace(identifier=item.document_id) for item in results]
        cases.append(
            EvaluationCase(
                case_id=record["id"],
                question=record["question"],
                relevant_ids=frozenset(record["relevant_ids"]),
            )
        )
    metrics = evaluate_cases(cases, ranked)
    report = {"retriever": "lexical_baseline", **asdict(metrics)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    failures = check_quality_gate(
        metrics,
        min_cases=args.min_cases,
        min_recall_at_5=args.min_recall_at_5,
        min_mrr=args.min_mrr,
        min_ndcg_at_5=args.min_ndcg_at_5,
    )
    if failures:
        print("Retrieval quality gate failed:\n- " + "\n- ".join(failures), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
