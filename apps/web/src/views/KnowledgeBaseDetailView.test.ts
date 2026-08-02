import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { i18n } from '@/i18n'
import { useChatStore } from '@/stores/chat'
import type { DocumentItem, DocumentStatus } from '@/stores/documents'
import { useKnowledgeBasesStore } from '@/stores/knowledgeBases'

import KnowledgeBaseDetailView from './KnowledgeBaseDetailView.vue'

const routerMocks = vi.hoisted(() => ({
  push: vi.fn(),
  route: null as unknown as { params: { knowledgeBaseId: string } },
}))

vi.mock('vue-router', async () => {
  const { reactive } = await import('vue')
  routerMocks.route = reactive({ params: { knowledgeBaseId: 'knowledge-base-id' } })
  return {
    useRoute: () => routerMocks.route,
    useRouter: () => ({ push: routerMocks.push }),
  }
})

const POLL_INTERVAL_MS = 2_000

function createDocument(status: DocumentStatus, id = 'document-id'): DocumentItem {
  return {
    id,
    knowledgeBaseId: 'knowledge-base-id',
    originalFilename: 'document.txt',
    contentType: 'text/plain',
    sizeBytes: 12,
    status,
    extractedText: null,
    errorMessage: null,
    createdAt: '2026-07-24T00:00:00Z',
    updatedAt: '2026-07-24T00:00:00Z',
  }
}

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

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

function mountView() {
  i18n.global.locale.value = 'en-US'
  const pinia = createPinia()
  setActivePinia(pinia)
  const knowledgeBases = useKnowledgeBasesStore()
  knowledgeBases.loaded = true
  knowledgeBases.items = [{
    id: 'knowledge-base-id',
    name: 'Test knowledge base',
    description: null,
    defaultLocale: 'en-US',
    documentCount: 0,
    createdAt: '2026-07-24T00:00:00Z',
    updatedAt: '2026-07-24T00:00:00Z',
  }]

  return mount(KnowledgeBaseDetailView, {
    global: {
      plugins: [pinia, i18n],
      stubs: { LocaleSwitch: true },
    },
  })
}

describe('KnowledgeBaseDetailView document status polling', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    routerMocks.push.mockReset()
    routerMocks.route.params.knowledgeBaseId = 'knowledge-base-id'
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    i18n.global.locale.value = 'zh-CN'
    vi.useRealTimers()
  })

  it('refreshes a processing document until it is processed', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([createDocument('processing')]))
      .mockResolvedValueOnce(jsonResponse([createDocument('processed')]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()

    await flushPromises()

    expect(wrapper.get('.document-status').text()).toBe('Processing')
    expect(vi.getTimerCount()).toBe(1)

    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    await flushPromises()

    expect(wrapper.get('.document-status').text()).toBe('Ready')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(vi.getTimerCount()).toBe(0)

    wrapper.unmount()
  })

  it('starts polling after an upload and stops when processing fails', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse(createDocument('processing')))
      .mockResolvedValueOnce(jsonResponse([createDocument('failed')]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()
    await flushPromises()

    const input = wrapper.get('input[type="file"]')
    Object.defineProperty(input.element, 'files', {
      configurable: true,
      value: [new File(['document'], 'document.txt', { type: 'text/plain' })],
    })
    await input.trigger('change')
    await flushPromises()

    expect(wrapper.get('.document-status').text()).toBe('Processing')
    expect(vi.getTimerCount()).toBe(1)

    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    await flushPromises()

    expect(wrapper.get('.document-status').text()).toBe('Failed')
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(vi.getTimerCount()).toBe(0)

    wrapper.unmount()
  })

  it('keeps the current list when a polling request fails', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([createDocument('processing')]))
      .mockRejectedValueOnce(new Error('temporarily unavailable'))
      .mockResolvedValueOnce(jsonResponse([createDocument('processed')]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()
    await flushPromises()

    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    await flushPromises()

    expect(wrapper.get('.document-status').text()).toBe('Processing')
    expect(wrapper.find('.loading-state').exists()).toBe(false)
    expect(vi.getTimerCount()).toBe(1)

    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    await flushPromises()

    expect(wrapper.get('.document-status').text()).toBe('Ready')
    expect(fetchMock).toHaveBeenCalledTimes(3)

    wrapper.unmount()
  })

  it('clears the refresh timer when the view is unmounted', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([createDocument('processing')]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()
    await flushPromises()

    expect(vi.getTimerCount()).toBe(1)

    wrapper.unmount()

    expect(vi.getTimerCount()).toBe(0)
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('renders document statuses in Chinese after switching to zh-CN', async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse([
      createDocument('uploaded', 'uploaded-document'),
      createDocument('processing', 'processing-document'),
      createDocument('processed', 'processed-document'),
      createDocument('failed', 'failed-document'),
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()

    await flushPromises()
    i18n.global.locale.value = 'zh-CN'
    await wrapper.vm.$nextTick()

    expect(wrapper.findAll('.document-status').map((status) => status.text())).toEqual([
      '已上传',
      '处理中',
      '已就绪',
      '失败',
    ])
    expect(wrapper.text()).not.toContain('Uploaded')
    expect(wrapper.text()).not.toContain('Processing')
    expect(wrapper.text()).not.toContain('Ready')
    expect(wrapper.text()).not.toContain('Failed')

    wrapper.unmount()
  })

  it('clears the previous answer when navigating to another knowledge base', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse([])))
    const wrapper = mountView()
    const chat = useChatStore()
    chat.conversationId = 'conversation-id'
    chat.answer = {
      conversationId: 'conversation-id',
      messageId: 'message-id',
      answer: 'Previous answer',
      citations: [],
      createdAt: '2026-07-24T00:00:00Z',
    }
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('Previous answer')

    routerMocks.route.params.knowledgeBaseId = 'another-knowledge-base'
    await wrapper.vm.$nextTick()

    expect(chat.knowledgeBaseId).toBe('another-knowledge-base')
    expect(chat.conversationId).toBeNull()
    expect(wrapper.text()).not.toContain('Previous answer')

    wrapper.unmount()
  })

  it('reloads documents and clears polling when navigating to another knowledge base', async () => {
    const oldDocument = { ...createDocument('processing', 'old-document'), originalFilename: 'old.txt' }
    const newDocument = {
      ...createDocument('processed', 'new-document'),
      knowledgeBaseId: 'another-knowledge-base',
      originalFilename: 'new.txt',
    }
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([oldDocument]))
      .mockResolvedValueOnce(jsonResponse([newDocument]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()

    await flushPromises()
    expect(wrapper.text()).toContain('old.txt')
    expect(vi.getTimerCount()).toBe(1)

    routerMocks.route.params.knowledgeBaseId = 'another-knowledge-base'
    await flushPromises()

    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/v1/knowledge-bases/another-knowledge-base/documents',
      expect.objectContaining({ credentials: 'include' }),
    )
    expect(wrapper.find('.document-status').text()).toBe('Ready')
    expect(wrapper.text()).toContain('new.txt')
    expect(wrapper.text()).not.toContain('old.txt')
    expect(vi.getTimerCount()).toBe(0)

    wrapper.unmount()
  })

  it('does not keep old documents when the new knowledge base fails to load', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([{ ...createDocument('processed', 'old-document'), originalFilename: 'old.txt' }]))
      .mockRejectedValueOnce(new Error('unavailable'))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()

    await flushPromises()
    expect(wrapper.text()).toContain('old.txt')

    routerMocks.route.params.knowledgeBaseId = 'another-knowledge-base'
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('Documents could not be loaded')
    expect(wrapper.find('.document-list').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('old.txt')

    wrapper.unmount()
  })

  it('shows only the error when streaming an answer fails', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(streamingResponse(['event: delta\ndata: {invalid}\n\n']))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mountView()

    await flushPromises()
    const textarea = wrapper.get('textarea')
    await textarea.setValue('What is it?')
    await wrapper.get('form.chat-form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('The answer could not be generated')
    expect(wrapper.find('.answer-panel').exists()).toBe(false)

    wrapper.unmount()
  })
})
