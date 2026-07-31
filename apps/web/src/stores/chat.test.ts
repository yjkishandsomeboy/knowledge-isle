import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

import type { ChatCitation } from './chat'
import { useChatStore } from './chat'

function streamingResponse(chunks: string[], status = 200): Response {
  const encoder = new TextEncoder()
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  })
  return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } })
}

const citation: ChatCitation = {
  documentId: 'document-id',
  filename: 'handbook.md',
  snippet: 'Knowledge Isle supports private documents.',
  rank: 1,
  chunkId: 'chunk-id',
  startOffset: 0,
  endOffset: 44,
}

describe('chat store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('appends delta events in stream order', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        streamingResponse([
          'event: delta\ndata: {"text":"Know',
          'ledge "}\n\n',
          'event: delta\ndata: {"text":"Isle"}\n\n',
          'event: delta\ndata: {"text":" works"}\n\n',
        ]),
      ),
    )

    const chat = useChatStore()
    const answer = await chat.askStream('knowledge-base-id', 'What is it?')

    expect(answer.answer).toBe('Knowledge Isle works')
    expect(chat.answer?.answer).toBe('Knowledge Isle works')
    expect(chat.asking).toBe(false)
  })

  it('stores done event metadata and citations', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        streamingResponse([
          'event: delta\ndata: {"text":"Answer"}\n\n',
          `event: done\ndata: ${JSON.stringify({
            conversationId: 'conversation-id',
            messageId: 'message-id',
            citations: [citation],
          })}\n\n`,
        ]),
      ),
    )

    const chat = useChatStore()
    const answer = await chat.askStream('knowledge-base-id', 'What is it?')

    expect(answer).toMatchObject({
      conversationId: 'conversation-id',
      messageId: 'message-id',
      answer: 'Answer',
      citations: [citation],
    })
    expect(chat.conversationId).toBe('conversation-id')
    expect(chat.asking).toBe(false)
  })

  it('starts a new conversation when asking in another knowledge base', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(streamingResponse([
        'event: delta\ndata: {"text":"First answer"}\n\n',
        'event: done\ndata: {"conversationId":"first-conversation","messageId":"first-message"}\n\n',
      ]))
      .mockResolvedValueOnce(streamingResponse([
        'event: delta\ndata: {"text":"Second answer"}\n\n',
        'event: done\ndata: {"conversationId":"second-conversation","messageId":"second-message"}\n\n',
      ]))
    vi.stubGlobal('fetch', fetchMock)
    const chat = useChatStore()

    await chat.askStream('first-knowledge-base', 'First question')
    chat.setKnowledgeBase('second-knowledge-base')

    expect(chat.answer).toBeNull()
    expect(chat.conversationId).toBeNull()

    await chat.askStream('second-knowledge-base', 'Second question')

    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      '/api/v1/knowledge-bases/second-knowledge-base/chat/stream',
      expect.objectContaining({
        body: JSON.stringify({ question: 'Second question', conversationId: null }),
      }),
    )
    expect(chat.answer?.answer).toBe('Second answer')
  })

  it.each([
    ['rejects a non-2xx response', Promise.resolve(new Response(null, { status: 503 }))],
    ['rejects a response without a body', Promise.resolve(new Response(null, { status: 200 }))],
    [
      'rejects an invalid event payload',
      Promise.resolve(streamingResponse(['event: delta\ndata: {invalid}\n\n'])),
    ],
  ])('%s and always clears asking', async (_description, response) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response))
    const chat = useChatStore()

    await expect(chat.askStream('knowledge-base-id', 'What is it?')).rejects.toThrow()
    expect(chat.answer).toBeNull()
    expect(chat.asking).toBe(false)
  })
})
