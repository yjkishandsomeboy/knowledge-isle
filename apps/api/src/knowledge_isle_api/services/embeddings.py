import logging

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
        body = response.json()
    except ValueError as error:
        logger.warning("embedding_response_invalid fallback_to_lexical error=%s", error)
        return None

    reason: str | None = None
    vectors: list[list[float]] = []
    if not isinstance(body, dict):
        reason = "response body is not an object"
    else:
        data = body.get("data")
        if not isinstance(data, list):
            reason = "response data is not an array"
        elif len(data) != len(texts):
            reason = "embedding vector count does not match input count"
        else:
            for item in data:
                if not isinstance(item, dict) or not isinstance(item.get("embedding"), list):
                    reason = "response contains a non-array embedding"
                    break
                vectors.append(item["embedding"])

    if reason is not None:
        logger.warning("embedding_response_invalid fallback_to_lexical reason=%s", reason)
        return None
    return vectors


def embedding_is_configured() -> bool:
    return bool(settings.ai_embeddings_enabled and settings.ai_base_url and settings.ai_api_key)
