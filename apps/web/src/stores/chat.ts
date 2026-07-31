import { defineStore } from 'pinia'

import { apiRequest } from '@/api/http'

export interface ChatCitation {
  documentId: string
  filename: string
  snippet: string
  rank: number
  chunkId: string | null
  startOffset: number | null
  endOffset: number | null
}

export interface ChatAnswer {
  conversationId: string
  messageId: string
  answer: string
  citations: ChatCitation[]
  createdAt: string
}

export const useChatStore = defineStore('chat', {
  state: () => ({
    knowledgeBaseId: null as string | null,
    conversationId: null as string | null,
    answer: null as ChatAnswer | null,
    asking: false,
  }),
  actions: {
    setKnowledgeBase(knowledgeBaseId: string) {
      if (this.knowledgeBaseId === knowledgeBaseId) return
      this.knowledgeBaseId = knowledgeBaseId
      this.conversationId = null
      this.answer = null
    },
    async ask(knowledgeBaseId: string, question: string) {
      this.setKnowledgeBase(knowledgeBaseId)
      this.asking = true
      try {
        const answer = await apiRequest<ChatAnswer>(
          `/knowledge-bases/${knowledgeBaseId}/chat`,
          {
            method: 'POST',
            body: JSON.stringify({
              question,
              conversationId: this.conversationId,
            }),
          },
        )
        if (this.knowledgeBaseId === knowledgeBaseId) {
          this.answer = answer
          this.conversationId = answer.conversationId
        }
        return answer
      } finally {
        this.asking = false
      }
    },
    async askStream(knowledgeBaseId: string, question: string) {
      this.setKnowledgeBase(knowledgeBaseId)
      this.asking = true
      this.answer = {
        conversationId: this.conversationId ?? '',
        messageId: '',
        answer: '',
        citations: [],
        createdAt: new Date().toISOString(),
      }
      const answer = this.answer
      try {
        const response = await fetch(`/api/v1/knowledge-bases/${knowledgeBaseId}/chat/stream`, {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question, conversationId: this.conversationId }),
        })
        if (!response.ok || !response.body) throw new Error('Streaming request failed')
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        for (;;) {
          const { value, done } = await reader.read()
          buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done })
          const events = buffer.split('\n\n')
          buffer = events.pop() ?? ''
          for (const event of events) {
            const dataLine = event.split('\n').find((line) => line.startsWith('data:'))
            if (!dataLine) continue
            const payload = JSON.parse(dataLine.slice(5).trim()) as { text?: string; conversationId?: string; messageId?: string; citations?: ChatCitation[] }
            if (payload.text) answer.answer += payload.text
            if (payload.conversationId) answer.conversationId = payload.conversationId
            if (payload.messageId) answer.messageId = payload.messageId
            if (payload.citations) answer.citations = payload.citations
            if (payload.conversationId && this.knowledgeBaseId === knowledgeBaseId) {
              this.conversationId = payload.conversationId
            }
          }
          if (done) break
        }
        return answer
      } catch (error) {
        if (this.answer === answer) this.answer = null
        throw error
      } finally {
        this.asking = false
      }
    },
  },
})
