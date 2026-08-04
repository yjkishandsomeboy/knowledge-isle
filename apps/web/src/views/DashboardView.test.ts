import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { i18n } from '@/i18n'

import DashboardView from './DashboardView.vue'

const routerMocks = vi.hoisted(() => ({
  push: vi.fn(),
}))

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerMocks.push }),
}))

function jsonResponse(body: unknown) {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

function createdKnowledgeBase() {
  return {
    id: 'knowledge-base-id',
    name: 'Product notes',
    description: null,
    defaultLocale: 'en-US',
    createdAt: '2026-07-28T00:00:00Z',
    updatedAt: '2026-07-28T00:00:00Z',
  }
}

describe('DashboardView knowledge bases', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    i18n.global.locale.value = 'zh-CN'
  })

  it('renders the document count returned by the API in both locales', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse([{
      id: 'knowledge-base-id',
      name: 'Product notes',
      description: null,
      defaultLocale: 'en-US',
      documentCount: 3,
      createdAt: '2026-07-28T00:00:00Z',
      updatedAt: '2026-07-28T00:00:00Z',
    }]))
    vi.stubGlobal('fetch', fetchMock)
    i18n.global.locale.value = 'en-US'
    const pinia = createPinia()
    setActivePinia(pinia)

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [pinia, i18n],
        stubs: { CreateKnowledgeBaseDialog: true, LocaleSwitch: true },
      },
    })
    await flushPromises()

    const documentCount = () => wrapper.get('.knowledge-base-card footer span:nth-child(2)')
    expect(documentCount().text()).toBe('3 documents')

    i18n.global.locale.value = 'zh-CN'
    await wrapper.vm.$nextTick()

    expect(documentCount().text()).toBe('3 份文档')
  })

  it('submits only one create request while creation is pending', async () => {
    let resolveCreate!: (response: Response) => void
    const pendingCreate = new Promise<Response>((resolve) => {
      resolveCreate = resolve
    })
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([]))
      .mockReturnValueOnce(pendingCreate)
    vi.stubGlobal('fetch', fetchMock)
    const pinia = createPinia()
    setActivePinia(pinia)

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [pinia, i18n],
        stubs: { LocaleSwitch: true },
      },
    })
    await flushPromises()

    await wrapper.get('.empty-state .primary-action').trigger('click')
    await wrapper.get('input[type="text"]').setValue('Product notes')
    const form = wrapper.get('.dialog-panel form')
    await form.trigger('submit')
    await form.trigger('submit')

    const createRequests = () => fetchMock.mock.calls.filter(([, options]) => options?.method === 'POST')
    expect(createRequests()).toHaveLength(1)
    expect(wrapper.get('.dialog-actions .primary-action').attributes('disabled')).toBeDefined()

    resolveCreate(jsonResponse(createdKnowledgeBase()))
    await flushPromises()

    expect(createRequests()).toHaveLength(1)
    expect(wrapper.findAll('.knowledge-base-card')).toHaveLength(1)
    expect(wrapper.find('.dialog-panel').exists()).toBe(false)
  })

  it('allows retrying after a create request fails', async () => {
    let resolveCreate!: (response: Response) => void
    const pendingCreate = new Promise<Response>((resolve) => {
      resolveCreate = resolve
    })
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([]))
      .mockReturnValueOnce(pendingCreate)
      .mockResolvedValueOnce(jsonResponse(createdKnowledgeBase()))
    vi.stubGlobal('fetch', fetchMock)
    const pinia = createPinia()
    setActivePinia(pinia)

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [pinia, i18n],
        stubs: { LocaleSwitch: true },
      },
    })
    await flushPromises()

    await wrapper.get('.empty-state .primary-action').trigger('click')
    await wrapper.get('input[type="text"]').setValue('Product notes')
    const form = wrapper.get('.dialog-panel form')
    await form.trigger('submit')

    expect(wrapper.get('.dialog-actions .primary-action').attributes('disabled')).toBeDefined()

    resolveCreate(new Response(JSON.stringify({ detail: 'Unavailable' }), {
      status: 500,
      headers: { 'Content-Type': 'application/json' },
    }))
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe('创建失败，请稍后重试。')
    expect(wrapper.get('.dialog-actions .primary-action').attributes('disabled')).toBeUndefined()

    await form.trigger('submit')
    await flushPromises()

    const createRequests = fetchMock.mock.calls.filter(([, options]) => options?.method === 'POST')
    expect(createRequests).toHaveLength(2)
    expect(wrapper.findAll('.knowledge-base-card')).toHaveLength(1)
    expect(wrapper.find('.dialog-panel').exists()).toBe(false)
  })
})
