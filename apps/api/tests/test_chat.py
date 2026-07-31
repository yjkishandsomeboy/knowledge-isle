import asyncio
import json

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_auth import setup_admin

from knowledge_isle_api.models.citation import Citation
from knowledge_isle_api.models.document import Document
from knowledge_isle_api.models.document_chunk import DocumentChunk
from knowledge_isle_api.models.message import Message
from knowledge_isle_api.services import ai_provider
from knowledge_isle_api.services.retrieval import RetrievedEvidence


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

    done = json.loads(response.text.partition("event: done\ndata: ")[2].partition("\n\n")[0])
    assert done["citations"] == []

    async def assert_persisted() -> None:
        from knowledge_isle_api.db.session import get_db_session
        from knowledge_isle_api.main import app

        override = app.dependency_overrides[get_db_session]
        async for session in override():
            message = await session.scalar(select(Message).where(Message.id == done["messageId"]))
            assert message is not None
            assert message.conversation_id == done["conversationId"]
            assert message.role == "assistant"
            assert message.content == "第一段第二段"
            citations = list(
                await session.scalars(select(Citation).where(Citation.message_id == message.id))
            )
            assert citations == []

    asyncio.run(assert_persisted())


def test_stream_chat_persists_citation_metadata(client: TestClient, monkeypatch) -> None:
    setup_admin(client)
    knowledge_base = client.post(
        "/api/v1/knowledge-bases", json={"name": "Stream citations"}
    ).json()

    async def seed_document() -> tuple[str, str]:
        from knowledge_isle_api.db.session import get_db_session
        from knowledge_isle_api.main import app

        override = app.dependency_overrides[get_db_session]
        async for session in override():
            document = Document(
                knowledge_base_id=knowledge_base["id"],
                original_filename="stream-handbook.md",
                object_key="test/stream-handbook.md",
                content_type="text/markdown",
                size_bytes=80,
                status="processed",
                extracted_text="Streaming answers retain traceable citations.",
            )
            session.add(document)
            await session.flush()
            chunk = DocumentChunk(
                document_id=document.id,
                chunk_index=0,
                content="Streaming answers retain traceable citations.",
                start_offset=4,
                end_offset=49,
                char_count=45,
            )
            session.add(chunk)
            await session.commit()
            return document.id, chunk.id
        raise AssertionError("Database session override did not yield a session")

    document_id, chunk_id = asyncio.run(seed_document())
    evidence = RetrievedEvidence(
        document_id=document_id,
        filename="stream-handbook.md",
        snippet="Streaming answers retain traceable citations.",
        score=3.0,
        chunk_id=chunk_id,
        start_offset=4,
        end_offset=49,
    )

    async def fake_retrieve(_session, *, knowledge_base_id, question, limit=6):
        assert knowledge_base_id == knowledge_base["id"]
        assert question == "user: How are streaming citations retained?"
        return [evidence]

    async def fake_stream(_question, retrieved_evidence, *, context=None):
        assert retrieved_evidence == [evidence]
        assert context == []
        yield "Streaming citations "
        yield "are persisted [1]."

    monkeypatch.setattr("knowledge_isle_api.services.chat.retrieve_evidence", fake_retrieve)
    monkeypatch.setattr("knowledge_isle_api.services.chat.stream_answer", fake_stream)
    response = client.post(
        f"/api/v1/knowledge-bases/{knowledge_base['id']}/chat/stream",
        json={"question": "How are streaming citations retained?"},
    )

    assert response.status_code == 200
    done = json.loads(response.text.partition("event: done\ndata: ")[2].partition("\n\n")[0])
    assert done["citations"] == [
        {
            "documentId": document_id,
            "filename": evidence.filename,
            "snippet": evidence.snippet,
            "rank": 1,
            "chunkId": chunk_id,
            "startOffset": evidence.start_offset,
            "endOffset": evidence.end_offset,
        }
    ]

    async def assert_persisted() -> None:
        from knowledge_isle_api.db.session import get_db_session
        from knowledge_isle_api.main import app

        override = app.dependency_overrides[get_db_session]
        async for session in override():
            message = await session.scalar(select(Message).where(Message.id == done["messageId"]))
            assert message is not None
            assert message.conversation_id == done["conversationId"]
            assert message.role == "assistant"
            assert message.content == "Streaming citations are persisted [1]."
            citations = list(
                await session.scalars(select(Citation).where(Citation.message_id == message.id))
            )
            assert len(citations) == 1
            citation = citations[0]
            response_citation = done["citations"][0]
            assert citation.document_id == response_citation["documentId"]
            assert citation.chunk_id == response_citation["chunkId"]
            assert citation.snippet == response_citation["snippet"]
            assert citation.rank == response_citation["rank"]
            assert citation.start_offset == response_citation["startOffset"]
            assert citation.end_offset == response_citation["endOffset"]

    asyncio.run(assert_persisted())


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
