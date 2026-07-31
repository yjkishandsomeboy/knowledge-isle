import asyncio
import logging
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy import Float, select
from sqlalchemy.ext.asyncio import AsyncSession

from knowledge_isle_api.models.document import Document
from knowledge_isle_api.models.document_chunk import DocumentChunk
from knowledge_isle_api.services.embeddings import embed_texts

logger = logging.getLogger("knowledge_isle.retrieval")


@dataclass(frozen=True)
class RetrievedEvidence:
    document_id: str
    filename: str
    snippet: str
    score: float
    chunk_id: str | None = None
    start_offset: int | None = None
    end_offset: int | None = None


def _cosine_distance(query_vector: list[float]):
    return DocumentChunk.embedding.op("<=>", return_type=Float)(query_vector)


def _terms(question: str) -> set[str]:
    return {term.lower() for term in re.findall(r"[\w\u4e00-\u9fff]+", question) if len(term) > 1}


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[RetrievedEvidence]],
    *,
    limit: int = 6,
    rank_constant: int = 60,
) -> list[RetrievedEvidence]:
    """Fuse channels by rank so unrelated score scales never mix directly."""
    if limit <= 0:
        return []
    if rank_constant <= 0:
        raise ValueError("rank_constant must be positive")

    scores: dict[str, float] = {}
    representatives: dict[str, RetrievedEvidence] = {}
    first_seen: dict[str, int] = {}
    sequence = 0
    for ranking in rankings:
        seen_in_channel: set[str] = set()
        for rank, item in enumerate(ranking, 1):
            key = item.chunk_id or item.document_id
            if key in seen_in_channel:
                continue
            seen_in_channel.add(key)
            scores[key] = scores.get(key, 0.0) + 1.0 / (rank_constant + rank)
            if key not in representatives:
                representatives[key] = item
                first_seen[key] = sequence
                sequence += 1

    keys = sorted(scores, key=lambda key: (-scores[key], first_seen[key]))[:limit]
    return [replace(representatives[key], score=scores[key]) for key in keys]


async def retrieve_evidence(
    session: AsyncSession,
    *,
    knowledge_base_id: str,
    question: str,
    limit: int = 6,
) -> list[RetrievedEvidence]:
    started = time.perf_counter()
    rows = list(await session.execute(
        select(Document, DocumentChunk)
        .outerjoin(DocumentChunk, DocumentChunk.document_id == Document.id)
        .where(
            Document.knowledge_base_id == knowledge_base_id,
            Document.status == "processed",
            Document.extracted_text.is_not(None),
        )
    ))
    documents = [(document, chunk) for document, chunk in rows]
    lexical, filename, semantic = await asyncio.gather(
        asyncio.to_thread(_lexical_search, documents, question),
        asyncio.to_thread(_filename_search, documents, question),
        _semantic_search(session, knowledge_base_id, question),
    )
    evidence = reciprocal_rank_fusion([lexical, filename, semantic], limit=limit)
    logger.info(
        "retrieval_complete knowledge_base_id=%s rows=%d lexical=%d filename=%d "
        "semantic=%d returned=%d fusion=rrf duration_ms=%.2f",
        knowledge_base_id,
        len(documents),
        len(lexical),
        len(filename),
        len(semantic),
        len(evidence),
        (time.perf_counter() - started) * 1000,
    )
    return evidence


async def _semantic_search(
    session: AsyncSession, knowledge_base_id: str, question: str
) -> list[RetrievedEvidence]:
    vectors = await embed_texts([question])
    if not vectors or not vectors[0]:
        return []
    bind = session.bind
    if bind is None or bind.dialect.name != "postgresql":
        return []
    query_vector = vectors[0]
    distance = _cosine_distance(query_vector).label("distance")
    rows = await session.execute(
        select(Document, DocumentChunk, distance)
        .join(DocumentChunk, DocumentChunk.document_id == Document.id)
        .where(
            Document.knowledge_base_id == knowledge_base_id,
            Document.status == "processed",
            DocumentChunk.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(12)
    )
    return [
        RetrievedEvidence(
            document.id,
            document.original_filename,
            chunk.content[:900].strip(),
            max(0.0, 1.0 - float(distance_value)) * 10,
            chunk.id,
            chunk.start_offset,
            chunk.end_offset,
        )
        for document, chunk, distance_value in rows
    ]


def _lexical_search(
    documents: list[tuple[Document, DocumentChunk | None]], question: str
) -> list[RetrievedEvidence]:
    terms = _terms(question)
    results: list[RetrievedEvidence] = []
    for document, chunk in documents:
        text = chunk.content if chunk is not None else (document.extracted_text or "")
        lowered = text.lower()
        score = float(sum(lowered.count(term) for term in terms))
        if score <= 0:
            continue
        first_position = min((lowered.find(term) for term in terms if term in lowered), default=0)
        start = max(0, first_position - 180)
        snippet = text[start : start + 900].strip()
        results.append(
            RetrievedEvidence(
                document.id, document.original_filename, snippet, score,
                chunk.id if chunk else None,
                (chunk.start_offset + start) if chunk else None,
                (chunk.start_offset + start + len(snippet)) if chunk else None,
            )
        )
    return sorted(results, key=lambda item: item.score, reverse=True)


def _filename_search(
    documents: list[tuple[Document, DocumentChunk | None]], question: str
) -> list[RetrievedEvidence]:
    terms = _terms(question)
    results: list[RetrievedEvidence] = []
    for document, chunk in documents:
        filename = document.original_filename.lower()
        score = float(sum(3 for term in terms if term in filename))
        if score > 0:
            results.append(
                RetrievedEvidence(
                    document.id,
                    document.original_filename,
                    (chunk.content if chunk else (document.extracted_text or ""))[:900].strip(),
                    score,
                    chunk.id if chunk else None,
                    chunk.start_offset if chunk else None,
                    chunk.end_offset if chunk else None,
                )
            )
    return sorted(results, key=lambda item: item.score, reverse=True)
