// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExternalSystemItem } from '@/lib/api'

const mockItems: ExternalSystemItem[] = [
  {
    id: 'builtin_eypai',
    title: '鳄鱼罗盘',
    url: 'https://www.eypai.net/index-v9.html',
    source: 'builtin',
    category: '盘面看板',
    description: '实时盘面与情绪看板',
    embed_mode: 'proxy',
    icon_url: '',
    order: 0,
    enabled: true,
    created_at: '2026-12-27T00:00:00+00:00',
    updated_at: '2026-12-27T00:00:00+00:00',
  },
  {
    id: 'builtin_jiucaishuo',
    title: '韭圈投研',
    url: 'https://jiucaishuo.com/strategy',
    source: 'builtin',
    category: '策略投研',
    description: '投研工作台',
    embed_mode: 'direct',
    icon_url: '',
    order: 1,
    enabled: true,
    created_at: '2026-12-27T00:00:00+00:00',
    updated_at: '2026-12-27T00:00:00+00:00',
  },
  {
    id: 'builtin_coderli_invest',
    title: '投资实验室',
    url: 'https://invest.coderli.com/tools',
    source: 'builtin',
    category: '工具箱',
    description: 'A股免费数据查询工具箱',
    embed_mode: 'direct',
    icon_url: '',
    order: 2,
    enabled: true,
    created_at: '2026-12-27T00:00:00+00:00',
    updated_at: '2026-12-27T00:00:00+00:00',
  },
  {
    id: 'ext_demo',
    title: '示例研报',
    url: 'https://example.com/reports',
    source: 'custom',
    category: '资讯舆情',
    description: '用户自定义站点',
    embed_mode: 'direct',
    icon_url: '',
    order: 3,
    enabled: true,
    created_at: '2026-12-27T00:00:00+00:00',
    updated_at: '2026-12-27T00:00:00+00:00',
  },
]

const apiMocks = vi.hoisted(() => ({
  externalSystemsList: vi.fn(),
  externalSystemsProxyToken: vi.fn(),
  externalSystemsCreate: vi.fn(),
  externalSystemsUpdate: vi.fn(),
  externalSystemsDelete: vi.fn(),
  externalSystemsProbeMeta: vi.fn(),
}))

vi.mock('@/lib/api', () => ({
  api: apiMocks,
}))

vi.mock('@/components/Toast', () => ({
  toast: vi.fn(),
}))

import { ExternalSystemsPage } from './Page'

let host: HTMLDivElement
let root: Root
let client: QueryClient

async function flush() {
  await act(async () => {
    await new Promise(resolve => setTimeout(resolve, 10))
  })
}

async function renderPage() {
  await act(async () => {
    root.render(
      <QueryClientProvider client={client}>
        <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          <ExternalSystemsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  })
  await flush()
  await flush()
}

function findButtonByText(text: string): HTMLButtonElement | undefined {
  return [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === text)
}

function findButtonByAria(label: string): HTMLButtonElement | undefined {
  return host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`) ?? undefined
}

describe('ExternalSystemsPage', () => {
  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
    localStorage.clear()
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    apiMocks.externalSystemsList.mockResolvedValue({
      items: mockItems,
      categories: ['盘面看板', '策略投研', '资讯舆情', '其他'],
    })
    apiMocks.externalSystemsProxyToken.mockResolvedValue({
      token: '9999999999.abcdef123456',
      expires_at: 9999999999,
    })
    apiMocks.externalSystemsDelete.mockResolvedValue({ ok: true })
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    client.clear()
    host.remove()
    vi.clearAllMocks()
  })

  it('renders left thumbnail cards, filters by source, and opens multiple tabs', async () => {
    await renderPage()

    expect(host.textContent).toContain('鳄鱼罗盘')
    expect(host.textContent).toContain('韭圈投研')
    expect(host.textContent).toContain('投资实验室')
    expect(host.textContent).toContain('示例研报')
    expect(host.querySelectorAll('[role="tab"]').length).toBe(1)
    // 默认关闭实时缩略图，首屏仅挂载右侧当前激活页签的 1 个 iframe（无左侧重复加载）
    expect(host.querySelectorAll('iframe').length).toBe(1)

    // 切换到「自定义」筛选
    const customBtn = findButtonByText('自定义')
    expect(customBtn).toBeTruthy()
    await act(async () => customBtn!.click())
    const asideText = host.querySelector('aside')?.textContent ?? ''
    expect(asideText).toContain('示例研报')
    expect(asideText).not.toContain('韭圈投研')

    // 切回「全部」并用新页签打开按钮增加多个页签
    const allBtn = findButtonByText('全部')
    await act(async () => allBtn!.click())
    const newTabBtn = findButtonByAria('新页签打开 韭圈投研')
    expect(newTabBtn).toBeTruthy()
    await act(async () => newTabBtn!.click())
    expect(host.querySelectorAll('[role="tab"]').length).toBe(2)
  })

  it('opens a new right-hand tab when receiving a verified open-tab postMessage from an iframe', async () => {
    await renderPage()

    const iframe = host.querySelector('iframe[title="鳄鱼罗盘"]') as HTMLIFrameElement | null
    expect(iframe).toBeTruthy()
    expect(iframe!.getAttribute('sandbox')).toBe('allow-scripts allow-forms allow-popups allow-downloads')

    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data: {
            __tspExt: 1,
            type: 'open-tab',
            url: 'https://www.eypai.net/etf-monitor-15m.html',
            title: 'ETF监控',
          },
          source: iframe!.contentWindow,
        }),
      )
    })

    const tabs = host.querySelectorAll('[role="tab"]')
    expect(tabs.length).toBe(2)
    expect(tabs[1].textContent).toContain('ETF监控')
    expect(tabs[1].getAttribute('aria-selected')).toBe('true')
  })

  it('allows deleting a default builtin site from the left card list', async () => {
    await renderPage()

    const delBtn = findButtonByAria('删除 鳄鱼罗盘')
    expect(delBtn).toBeTruthy()
    await act(async () => delBtn!.click())
    const confirmBtn = findButtonByText('删')
    expect(confirmBtn).toBeTruthy()
    await act(async () => confirmBtn!.click())
    await flush()

    expect(apiMocks.externalSystemsDelete).toHaveBeenCalledWith('builtin_eypai')
  })
})
