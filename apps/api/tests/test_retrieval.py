from sqlalchemy import Float

from knowledge_isle_api.services.retrieval import (
    RetrievedEvidence,
    _cosine_distance,
    reciprocal_rank_fusion,
)


def evidence(filename: str, snippet: str, score: float, chunk_id: str) -> RetrievedEvidence:
    return RetrievedEvidence("doc", filename, snippet, score, chunk_id)


def test_rrf_rewards_evidence_found_by_multiple_channels() -> None:
    lexical = [
        evidence("guide.md", "仅关键词命中", 1000, "chunk-a"),
        evidence("guide.md", "多通道命中", 1, "chunk-b"),
    ]
    semantic = [evidence("guide.md", "多通道命中", 0.01, "chunk-b")]

    ranked = reciprocal_rank_fusion([lexical, semantic], limit=2)

    assert [item.chunk_id for item in ranked] == ["chunk-b", "chunk-a"]
    assert ranked[0].score > ranked[1].score


def test_rrf_counts_a_duplicate_only_once_per_channel() -> None:
    duplicated = evidence("guide.md", "重复片段", 99, "chunk-a")
    other = evidence("guide.md", "其他片段", 1, "chunk-b")

    ranked = reciprocal_rank_fusion([[duplicated, duplicated], [other]], limit=2)

    assert [item.chunk_id for item in ranked] == ["chunk-a", "chunk-b"]


def test_cosine_distance_expression_returns_a_float() -> None:
    distance = _cosine_distance([0.0])

    assert isinstance(distance.type, Float)
