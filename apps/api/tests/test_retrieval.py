from sqlalchemy import Float

from knowledge_isle_api.models.document import Document
from knowledge_isle_api.services.retrieval import (
    RetrievedEvidence,
    _cosine_distance,
    _lexical_search,
    _terms,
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


def test_lexical_search_matches_shared_chinese_keywords() -> None:
    document = Document(
        id="doc-1",
        knowledge_base_id="kb-1",
        original_filename="expense-guide.md",
        object_key="kb-1/expense-guide.md",
        content_type="text/markdown",
        size_bytes=42,
        status="processed",
        extracted_text="员工报销时须提交发票和审批记录。",
    )

    results = _lexical_search([(document, None)], "差旅费用要怎么申请报销？")

    assert [item.document_id for item in results] == ["doc-1"]
    assert results[0].snippet == document.extracted_text


def test_terms_preserves_english_words() -> None:
    assert _terms("How does expense reimbursement work?") == {
        "does",
        "expense",
        "how",
        "reimbursement",
        "work",
    }


def test_cosine_distance_expression_returns_a_float() -> None:
    distance = _cosine_distance([0.0])

    assert isinstance(distance.type, Float)
