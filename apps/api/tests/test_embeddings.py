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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response_payload",
    [
        ValueError("invalid json"),
        {},
        {"data": [{"embedding": [0.1]}, {"embedding": [0.2]}]},
        {"data": [{"embedding": "not-a-vector"}]},
    ],
)
async def test_invalid_embedding_provider_response_falls_back(
    monkeypatch: pytest.MonkeyPatch, response_payload: object
) -> None:
    monkeypatch.setattr(settings, "ai_embeddings_enabled", True)
    monkeypatch.setattr(settings, "ai_base_url", "https://embedding.example")
    monkeypatch.setattr(settings, "ai_api_key", "test-key")

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            if isinstance(response_payload, ValueError):
                raise response_payload
            return response_payload

    class Client:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def post(self, *_args: object, **_kwargs: object) -> Response:
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", Client)

    assert await embed_texts(["text"]) is None


@pytest.mark.asyncio
async def test_valid_embedding_provider_response_returns_vectors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ai_embeddings_enabled", True)
    monkeypatch.setattr(settings, "ai_base_url", "https://embedding.example")
    monkeypatch.setattr(settings, "ai_api_key", "test-key")

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, list[dict[str, list[float]]]]:
            return {"data": [{"embedding": [0.1, 0.2]}]}

    class Client:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def post(self, *_args: object, **_kwargs: object) -> Response:
            return Response()

    monkeypatch.setattr(httpx, "AsyncClient", Client)

    assert await embed_texts(["text"]) == [[0.1, 0.2]]
