import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from knowledge_isle_api.core.config import settings
from knowledge_isle_api.services.retrieval import RetrievedEvidence

logger = logging.getLogger("knowledge_isle.ai")


def _context_text(context: list[Any] | None) -> str:
    if not context:
        return ""
    return "\n".join(f"{item.role}: {item.content}" for item in context[-6:])


async def generate_answer(
    question: str, evidence: list[RetrievedEvidence], *, context: list[Any] | None = None
) -> str:
    started = time.perf_counter()
    if not evidence:
        return "没有在当前知识库中找到足够相关的内容。"
    if not settings.ai_base_url or not settings.ai_api_key:
        sources = "\n".join(f"[{index}] {item.snippet}" for index, item in enumerate(evidence, 1))
        return f"AI 服务尚未配置。已找到以下相关原文片段：\n\n{sources}"

    evidence_text = "\n\n".join(
        f"[{index}] 文件：{item.filename}\n{item.snippet}"
        for index, item in enumerate(evidence, 1)
    )
    history = _context_text(context)
    payload = {
        "model": settings.ai_model,
        "input": [
            {
                "role": "system",
                "content": (
                    "你是 Knowledge Isle 的知识库助手。只根据提供的资料回答；"
                    "资料不足时明确说明。使用 [1] 形式标注引用，不要编造资料。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"对话历史：\n{history}\n\n问题：{question}\n\n资料：\n{evidence_text}"
                ),
            },
        ],
    }
    headers = {"Authorization": f"Bearer {settings.ai_api_key}"}
    async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
        response = await client.post(
            f"{settings.ai_base_url.rstrip('/')}/responses", json=payload, headers=headers
        )
        response.raise_for_status()
    answer = _extract_output_text(response.json())
    logger.info(
        "answer_complete provider=responses duration_ms=%.2f",
        (time.perf_counter() - started) * 1000,
    )
    return answer


async def stream_answer(
    question: str, evidence: list[RetrievedEvidence], *, context: list[Any] | None = None
) -> AsyncIterator[str]:
    """Yield output-text deltas from Responses API, with a local fallback."""
    if not settings.ai_base_url or not settings.ai_api_key:
        fallback = await generate_answer(question, evidence, context=context)
        for index in range(0, len(fallback), 80):
            yield fallback[index : index + 80]
        return
    evidence_text = "\n\n".join(
        f"[{index}] 文件：{item.filename}\n{item.snippet}"
        for index, item in enumerate(evidence, 1)
    )
    history = _context_text(context)
    payload = {
        "model": settings.ai_model,
        "stream": True,
        "input": [
            {
                "role": "system",
                "content": "只根据提供的资料回答，并使用 [1] 格式标注引用；资料不足时明确说明。",
            },
            {
                "role": "user",
                "content": (
                    f"对话历史：\n{history}\n\n问题：{question}\n\n资料：\n{evidence_text}"
                ),
            },
        ],
    }
    headers = {"Authorization": f"Bearer {settings.ai_api_key}"}
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client, client.stream(
            "POST", f"{settings.ai_base_url.rstrip('/')}/responses", json=payload, headers=headers
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                value = line[5:].strip()
                if not value or value == "[DONE]":
                    continue
                try:
                    event = json.loads(value)
                except json.JSONDecodeError:
                    continue
                delta = event.get("delta")
                if event.get("type") == "response.output_text.delta" and isinstance(delta, str):
                    yield delta
    logger.info(
        "answer_stream_complete provider=responses duration_ms=%.2f",
        (time.perf_counter() - started) * 1000,
    )


def _extract_output_text(body: dict[str, Any]) -> str:
    if isinstance(body.get("output_text"), str):
        return body["output_text"]
    texts: list[str] = []
    for output in body.get("output", []):
        for content in output.get("content", []):
            text = content.get("text")
            if isinstance(text, str):
                texts.append(text)
    if not texts:
        raise ValueError("AI provider returned no text output")
    return "\n".join(texts)
