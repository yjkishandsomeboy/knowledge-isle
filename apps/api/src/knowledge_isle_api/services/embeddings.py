import logging
from typing import cast

import httpx

from knowledge_isle_api.core.config import settings

logger = logging.getLogger("knowledge_isle.embeddings")


async def embed_texts(texts: list[str]) -> list[list[float]] | None:
    """Request embeddings only when explicitly enabled; absent config keeps MVP behavior."""
    if not texts or not settings.ai_embeddings_enabled:
        return None
    if not settings.ai_base_url or not settings.ai_api_key:
        return None
    payload = {"model": settings.ai_embedding_model, "input": texts}
    headers = {"Authorization": f"Bearer {settings.ai_api_key}"}
    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            response = await client.post(
                f"{settings.ai_base_url.rstrip('/')}/embeddings", json=payload, headers=headers
            )
            response.raise_for_status()
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("embedding_request_failed fallback_to_lexical error=%s", error)
        return None
    try:
        data = response.json()
    except ValueError as error:
        logger.warning("embedding_response_invalid fallback_to_lexical error=%s", error)
        return None

    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        logger.warning("embedding_response_invalid fallback_to_lexical reason=missing_data")
        return None

    vectors = [item.get("embedding") if isinstance(item, dict) else None for item in data["data"]]
    if len(vectors) != len(texts) or not all(isinstance(vector, list) for vector in vectors):
        logger.warning("embedding_response_invalid fallback_to_lexical reason=invalid_vector_batch")
        return None
    return [cast(list[float], vector) for vector in vectors]


def embedding_is_configured() -> bool:
    return bool(settings.ai_embeddings_enabled and settings.ai_base_url and settings.ai_api_key)
