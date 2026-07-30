from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import setup_admin

from knowledge_isle_api.models.document import Document
from knowledge_isle_api.models.document_chunk import DocumentChunk
from knowledge_isle_api.services import ai_provider


def test_chat_retrieves_evidence_and_saves_citations(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Product"}).json()

    async def seed_document() -> None:
        from knowledge_isle_api.db.session import get_db_session
        from knowledge_isle_api.main import app

        override = app.dependency_overrides[get_db_session]
        async for session in override():
            document = Document(
                    knowledge_base_id=knowledge_base["id"],
                    original_filename="handbook.md",
                    object_key="test/handbook.md",
                    content_type="text/markdown",
                    size_bytes=100,
                    status="processed",
                    extracted_text=(
                        "Knowledge Isle supports private documents and traceable citations."
                    ),
                )
            session.add(document)
            await session.flush()
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    chunk_index=0,
                    content="Knowledge Isle supports private documents and traceable citations.",
                    start_offset=0,
                    end_offset=65,
                    char_count=65,
                )
            )
            await session.commit()
            assert await session.scalar(select(Document.id)) is not None

    import asyncio

    asyncio.run(seed_document())

    async def fake_answer(_question, evidence, *, context=None) -> str:
        assert evidence
        assert context == []
        return "The platform supports private documents [1]."

    monkeypatch.setattr(ai_provider, "generate_answer", fake_answer)
    monkeypatch.setattr("knowledge_isle_api.services.chat.generate_answer", fake_answer)

    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat",
        json={"question": "What private documents does Knowledge Isle support?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "The platform supports private documents [1]."
    assert body["citations"][0]["filename"] == "handbook.md"
    assert body["citations"][0]["chunkId"]
    assert body["conversationId"]


def test_chat_excludes_current_question_from_retrieval_and_ai_context(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Context"}).json()
    previous_question = "What does the handbook cover?"
    current_question = "Does it mention private documents?"
    retrieval_questions: list[str] = []
    ai_calls: list[tuple[str, list[tuple[str, str]]]] = []

    async def fake_retrieve(_session, *, knowledge_base_id, question, limit=6):
        assert knowledge_base_id == knowledge_base["id"]
        retrieval_questions.append(question)
        return []

    async def fake_answer(question, _evidence, *, context=None) -> str:
        ai_calls.append(
            (question, [(message.role, message.content) for message in context or []])
        )
        return "The previous answer." if question == previous_question else "The current answer."

    monkeypatch.setattr("knowledge_isle_api.services.chat.retrieve_evidence", fake_retrieve)
    monkeypatch.setattr("knowledge_isle_api.services.chat.generate_answer", fake_answer)

    first_response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat",
        json={"question": previous_question},
    )
    conversation_id = first_response.json()["conversationId"]
    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat",
        json={"question": current_question, "conversationId": conversation_id},
    )

    assert first_response.status_code == 200
    assert response.status_code == 200
    assert ai_calls[0][1] == []
    previous_context = [
        ("user", previous_question),
        ("assistant", "The previous answer."),
    ]
    assert retrieval_questions[0] == f"user: {previous_question}"
    assert retrieval_questions[0].count(previous_question) == 1
    retrieval_lines = retrieval_questions[1].splitlines()
    assert retrieval_lines[:-1] == [
        f"user: {previous_question}",
        "assistant: The previous answer.",
    ]
    assert retrieval_lines[-1] == f"user: {current_question}"
    assert retrieval_questions[1].count(current_question) == 1
    assert ai_calls[1][0] == current_question
    assert ai_calls[1][1] == previous_context
    assert all(content != current_question for _, content in ai_calls[1][1])


def test_chat_requires_authentication(client: TestClient) -> None:
    response = client.post(
        "/api/v1/knowledge-bases/missing/chat", json={"question": "Hello"}
    )

    assert response.status_code == 401


def test_chat_limits_provider_context_to_six_messages_in_order(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Context limit"}).json()
    questions = [f"Question {index}" for index in range(1, 5)]
    current_question = "Question 5"
    contexts: list[list[tuple[str, str]]] = []

    async def fake_retrieve(_session, *, knowledge_base_id, question, limit=6):
        assert knowledge_base_id == knowledge_base["id"]
        return []

    async def fake_answer(question, _evidence, *, context=None) -> str:
        contexts.append([(message.role, message.content) for message in context or []])
        return f"Answer for {question}"

    monkeypatch.setattr("knowledge_isle_api.services.chat.retrieve_evidence", fake_retrieve)
    monkeypatch.setattr("knowledge_isle_api.services.chat.generate_answer", fake_answer)

    conversation_id = None
    for question in [*questions, current_question]:
        response = client.post(
            f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat",
            json={"question": question, "conversationId": conversation_id},
        )
        assert response.status_code == 200
        conversation_id = response.json()["conversationId"]

    assert contexts[-1] == [
        ("user", "Question 2"),
        ("assistant", "Answer for Question 2"),
        ("user", "Question 3"),
        ("assistant", "Answer for Question 3"),
        ("user", "Question 4"),
        ("assistant", "Answer for Question 4"),
    ]


def test_stream_chat_returns_deltas_and_done_event(client: TestClient, monkeypatch) -> None:
    setup_admin(client)
    knowledge_base = client.post("/api/v1/knowledge-bases", json={"name": "Stream"}).json()
    retrieval_questions: list[str] = []

    async def fake_retrieve(_session, *, knowledge_base_id, question, limit=6):
        assert knowledge_base_id == knowledge_base["id"]
        retrieval_questions.append(question)
        return []

    async def fake_stream(_question, _evidence, *, context=None):
        assert context == []
        yield "第一段"
        yield "第二段"

    monkeypatch.setattr("knowledge_isle_api.services.chat.retrieve_evidence", fake_retrieve)
    monkeypatch.setattr("knowledge_isle_api.services.chat.stream_answer", fake_stream)
    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat/stream",
        json={"question": "流式测试"},
    )

    assert response.status_code == 200
    assert "event: delta" in response.text
    assert '"text": "第一段"' in response.text
    assert "event: done" in response.text
    assert retrieval_questions == ["user: 流式测试"]
    assert retrieval_questions[0].count("流式测试") == 1


def test_stream_chat_excludes_current_question_from_retrieval_and_ai_context(
    client: TestClient, monkeypatch
) -> None:
    setup_admin(client)
    knowledge_base = client.post(
        "/api/v1/knowledge-bases", json={"name": "Stream context"}
    ).json()
    previous_question = "What was discussed before?"
    current_question = "What should be retrieved now?"

    async def fake_answer(_question, _evidence, *, context=None) -> str:
        assert context == []
        return "The previous stream answer."

    monkeypatch.setattr("knowledge_isle_api.services.chat.generate_answer", fake_answer)
    first_response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat",
        json={"question": previous_question},
    )
    conversation_id = first_response.json()["conversationId"]

    retrieval_questions: list[str] = []
    stream_calls: list[tuple[str, list[tuple[str, str]]]] = []

    async def fake_retrieve(_session, *, knowledge_base_id, question, limit=6):
        assert knowledge_base_id == knowledge_base["id"]
        retrieval_questions.append(question)
        return []

    async def fake_stream(question, _evidence, *, context=None):
        stream_calls.append(
            (question, [(message.role, message.content) for message in context or []])
        )
        yield "Current stream answer."

    monkeypatch.setattr("knowledge_isle_api.services.chat.retrieve_evidence", fake_retrieve)
    monkeypatch.setattr("knowledge_isle_api.services.chat.stream_answer", fake_stream)
    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat/stream",
        json={"question": current_question, "conversationId": conversation_id},
    )

    assert first_response.status_code == 200
    assert response.status_code == 200
    previous_context = [
        ("user", previous_question),
        ("assistant", "The previous stream answer."),
    ]
    retrieval_lines = retrieval_questions[0].splitlines()
    assert retrieval_lines[:-1] == [
        f"user: {previous_question}",
        "assistant: The previous stream answer.",
    ]
    assert retrieval_lines[-1] == f"user: {current_question}"
    assert retrieval_questions[0].count(current_question) == 1
    assert stream_calls[0][0] == current_question
    assert stream_calls[0][1] == previous_context
    assert all(content != current_question for _, content in stream_calls[0][1])
