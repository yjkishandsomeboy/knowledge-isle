from collections.abc import AsyncIterator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from knowledge_isle_api.models.citation import Citation
from knowledge_isle_api.models.conversation import Conversation
from knowledge_isle_api.models.message import Message
from knowledge_isle_api.services.ai_provider import generate_answer, stream_answer
from knowledge_isle_api.services.retrieval import RetrievedEvidence, retrieve_evidence

MAX_CONTEXT_MESSAGES = 6


async def _recent_context(session: AsyncSession, conversation_id: str) -> list[Message]:
    result = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(MAX_CONTEXT_MESSAGES)
    )
    return list(reversed(list(result)))


def _search_question(question: str, history: list[Message]) -> str:
    recent = [f"{item.role}: {item.content}" for item in history[-4:]]
    return "\n".join([*recent, f"user: {question}"])


async def ask_question(
    session: AsyncSession,
    *,
    knowledge_base_id: str,
    owner_id: str,
    question: str,
    conversation_id: str | None,
) -> tuple[Conversation, Message, list[RetrievedEvidence]]:
    conversation = None
    if conversation_id is not None:
        conversation = await session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.knowledge_base_id == knowledge_base_id,
                Conversation.owner_id == owner_id,
            )
        )
    if conversation is None:
        conversation = Conversation(
            knowledge_base_id=knowledge_base_id,
            owner_id=owner_id,
            title=question.strip()[:200],
        )
        session.add(conversation)
        await session.flush()

    user_message = Message(
        conversation_id=conversation.id,
        role="user",
        content=question.strip(),
    )
    session.add(user_message)
    context = await _recent_context(session, conversation.id)
    evidence = await retrieve_evidence(
        session,
        knowledge_base_id=knowledge_base_id,
        question=_search_question(question, context),
    )
    answer = await generate_answer(question, evidence, context=context)
    assistant_message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=answer,
    )
    session.add(assistant_message)
    await session.flush()
    session.add_all(
        Citation(
            message_id=assistant_message.id,
            document_id=item.document_id,
            chunk_id=item.chunk_id,
            snippet=item.snippet,
            rank=index,
            start_offset=item.start_offset,
            end_offset=item.end_offset,
        )
        for index, item in enumerate(evidence, 1)
    )
    await session.commit()
    await session.refresh(assistant_message)
    return conversation, assistant_message, evidence


async def prepare_question(
    session: AsyncSession,
    *,
    knowledge_base_id: str,
    owner_id: str,
    question: str,
    conversation_id: str | None,
) -> tuple[Conversation, Message, list[RetrievedEvidence]]:
    conversation = None
    if conversation_id is not None:
        conversation = await session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.knowledge_base_id == knowledge_base_id,
                Conversation.owner_id == owner_id,
            )
        )
    if conversation is None:
        conversation = Conversation(
            knowledge_base_id=knowledge_base_id, owner_id=owner_id, title=question.strip()[:200]
        )
        session.add(conversation)
        await session.flush()
    user_message = Message(conversation_id=conversation.id, role="user", content=question.strip())
    session.add(user_message)
    history = await _recent_context(session, conversation.id)
    search_question = _search_question(question, history)
    evidence = await retrieve_evidence(
        session, knowledge_base_id=knowledge_base_id, question=search_question
    )
    await session.flush()
    return conversation, user_message, evidence


async def stream_question(
    session: AsyncSession,
    *,
    knowledge_base_id: str,
    owner_id: str,
    question: str,
    conversation_id: str | None,
) -> AsyncIterator[tuple[str, object]]:
    conversation, _, evidence = await prepare_question(
        session,
        knowledge_base_id=knowledge_base_id,
        owner_id=owner_id,
        question=question,
        conversation_id=conversation_id,
    )
    parts: list[str] = []
    context = await _recent_context(session, conversation.id)
    async for delta in stream_answer(question, evidence, context=context):
        parts.append(delta)
        yield "delta", delta
    answer = "".join(parts)
    assistant_message = Message(conversation_id=conversation.id, role="assistant", content=answer)
    session.add(assistant_message)
    await session.flush()
    session.add_all(
        Citation(
            message_id=assistant_message.id,
            document_id=item.document_id,
            chunk_id=item.chunk_id,
            snippet=item.snippet,
            rank=index,
            start_offset=item.start_offset,
            end_offset=item.end_offset,
        )
        for index, item in enumerate(evidence, 1)
    )
    await session.commit()
    await session.refresh(assistant_message)
    yield "done", (conversation, assistant_message, evidence)
