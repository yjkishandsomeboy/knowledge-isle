from sqlalchemy import Float

from knowledge_isle_api.services.retrieval import (
    RetrievedEvidence,
    _cosine_distance,
    rerank_evidence,
)


def evidence(filename: str, snippet: str, score: float, chunk_id: str) -> RetrievedEvidence:
    return RetrievedEvidence("doc", filename, snippet, score, chunk_id)


def test_rerank_prefers_query_term_coverage_and_removes_duplicate_chunks() -> None:
    items = [
        evidence("guide.md", "完全不相关的段落", 3, "chunk-a"),
        evidence("guide.md", "报销流程需要提交发票", 2, "chunk-b"),
        evidence("guide.md", "重复片段", 99, "chunk-a"),
    ]

    ranked = rerank_evidence(items, "报销流程", limit=2)

    assert [item.chunk_id for item in ranked] == ["chunk-b", "chunk-a"]


def test_cosine_distance_expression_returns_a_float() -> None:
    distance = _cosine_distance([0.0])

    assert isinstance(distance.type, Float)
