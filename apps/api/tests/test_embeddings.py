import httpx
import pytest

from knowledge_isle_api.core.config import settings
from knowledge_isle_api.services.embeddings import embed_texts, embedding_is_configured


class FakeResponse:
    def __init__(self, body: object = None, *, json_error: ValueError | None = None) -> None:
        self.body = body
        self.json_error = json_error

    def raise_for_status(self) -> None:
        return None

    def json(self) -> object:
        if self.json_error is not None:
            raise self.json_error
        return self.body


class FakeClient:
    response: FakeResponse

    def __init__(self, **_kwargs: object) -> None:
        pass

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def post(self, *_args: object, **_kwargs: object) -> FakeResponse:
        return self.response


def configure_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ai_embeddings_enabled", True)
    monkeypatch.setattr(settings, "ai_base_url", "https://embedding.example")
    monkeypatch.setattr(settings, "ai_api_key", "test-key")


def test_embeddings_are_disabled_without_explicit_configuration() -> None:
    assert embedding_is_configured() is False


@pytest.mark.asyncio
async def test_embedding_provider_failure_falls_back_without_breaking_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_embeddings(monkeypatch)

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
    "body",
    [
        None,
        {"data": None},
        {"data": []},
        {"data": [{"embedding": "not-a-vector"}]},
        {"data": [{"other": [0.1]}]},
    ],
)
async def test_invalid_embedding_response_falls_back(
    monkeypatch: pytest.MonkeyPatch, body: object
) -> None:
    configure_embeddings(monkeypatch)
    FakeClient.response = FakeResponse(body)
    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    assert await embed_texts(["text"]) is None


@pytest.mark.asyncio
async def test_invalid_embedding_json_falls_back_and_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    configure_embeddings(monkeypatch)
    FakeClient.response = FakeResponse(json_error=ValueError("invalid json"))
    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    assert await embed_texts(["text"]) is None
    assert "embedding_response_invalid fallback_to_lexical" in caplog.text


@pytest.mark.asyncio
async def test_valid_embedding_response_returns_vectors(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_embeddings(monkeypatch)
    FakeClient.response = FakeResponse(
        {"data": [{"embedding": [0.1, 0.2]}, {"embedding": [0.3, 0.4]}]}
    )
    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)

    assert await embed_texts(["first", "second"]) == [[0.1, 0.2], [0.3, 0.4]]
