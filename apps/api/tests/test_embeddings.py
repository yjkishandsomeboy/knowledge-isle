import httpx
import pytest

from knowledge_isle_api.core.config import settings
from knowledge_isle_api.services.embeddings import embed_texts, embedding_is_configured


def test_embeddings_are_disabled_without_explicit_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ai_embeddings_enabled", False)

    assert embedding_is_configured() is False


@pytest.mark.asyncio
async def test_embedding_provider_failure_falls_back_without_breaking_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ai_embeddings_enabled", True)
    monkeypatch.setattr(settings, "ai_base_url", "https://embedding.example")
    monkeypatch.setattr(settings, "ai_api_key", "test-key")

    class BrokenClient:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> "BrokenClient":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def post(self, *_args: object, **_kwargs: object) -> None:
            raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "AsyncClient", BrokenClient)

    assert await embed_texts(["text"]) is None
