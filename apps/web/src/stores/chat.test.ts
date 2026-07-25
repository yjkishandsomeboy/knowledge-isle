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
    expect(chat.asking).toBe(false)
  })
})
