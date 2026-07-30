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

describe('DashboardView knowledge base document count', () => {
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
})
