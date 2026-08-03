import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { i18n } from '@/i18n'
import { useKnowledgeBasesStore, type KnowledgeBase } from '@/stores/knowledgeBases'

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

describe('DashboardView', () => {
  afterEach(() => {
    vi.restoreAllMocks()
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

  it('prevents duplicate create submissions while a request is in progress', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse([])))
    const pinia = createPinia()
    setActivePinia(pinia)
    const knowledgeBases = useKnowledgeBasesStore()
    let resolveCreate!: (value: KnowledgeBase) => void
    const createPromise = new Promise<KnowledgeBase>((resolve) => {
      resolveCreate = resolve
    })
    const createSpy = vi.spyOn(knowledgeBases, 'create').mockReturnValue(createPromise)

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [pinia, i18n],
        stubs: { LocaleSwitch: true },
      },
    })
    await flushPromises()
    await wrapper.get('.empty-state button').trigger('click')
    await wrapper.get('input').setValue('Product notes')

    const form = wrapper.get('form')
    void form.trigger('submit')
    void form.trigger('submit')
    await wrapper.vm.$nextTick()

    expect(createSpy).toHaveBeenCalledTimes(1)
    const submitButton = wrapper.get<HTMLButtonElement>('button[type="submit"]')
    expect(submitButton.element.disabled).toBe(true)
    expect(submitButton.text()).toBe('处理中…')

    resolveCreate({
      id: 'knowledge-base-id',
      name: 'Product notes',
      description: null,
      defaultLocale: 'zh-CN',
      documentCount: 0,
      createdAt: '2026-08-03T00:00:00Z',
      updatedAt: '2026-08-03T00:00:00Z',
    })
    await flushPromises()

    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  })

  it('allows retrying after a create request fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse([])))
    const pinia = createPinia()
    setActivePinia(pinia)
    const knowledgeBases = useKnowledgeBasesStore()
    const createSpy = vi.spyOn(knowledgeBases, 'create')
      .mockRejectedValueOnce(new Error('temporarily unavailable'))
      .mockResolvedValueOnce({
        id: 'knowledge-base-id',
        name: 'Product notes',
        description: null,
        defaultLocale: 'zh-CN',
        documentCount: 0,
        createdAt: '2026-08-03T00:00:00Z',
        updatedAt: '2026-08-03T00:00:00Z',
      })

    const wrapper = mount(DashboardView, {
      global: {
        plugins: [pinia, i18n],
        stubs: { LocaleSwitch: true },
      },
    })
    await flushPromises()
    await wrapper.get('.empty-state button').trigger('click')
    await wrapper.get('input').setValue('Product notes')

    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe('创建失败，请稍后重试。')
    expect(wrapper.get<HTMLButtonElement>('button[type="submit"]').element.disabled).toBe(false)

    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(createSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  })
})
