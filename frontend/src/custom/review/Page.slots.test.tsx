// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ReviewPage } from './Page'

const mocks = vi.hoisted(() => ({
  reviewContext: vi.fn(async () => ({
    as_of: '2026-12-04',
    slot: 'midday',
    slot_meta: {
      id: 'midday',
      label: '午盘前瞻',
      short: '午盘',
      default_hour: 12,
      default_minute: 55,
      default_time: '12:55',
      description: '午盘',
    },
    recommended_slot: 'midday',
    slots: [],
    global: {
      items: [
        { code: 'usIXIC', name: '纳斯达克综合', market: '美股', source: '腾讯行情', value: 19600, change: 1.25, time: '2026-12-04 05:00' },
        { code: 'hkHSI', name: '恒生指数', market: '港股', source: '腾讯行情', value: 20100, change: -0.45, time: '2026-12-04 12:30' },
      ],
      fetched_at: '2026-12-04T12:55:00',
    },
    news: {
      items: [
        {
          id: 'n1',
          title: '午间产业重磅利好落地',
          summary: '重点利好芯片与算力环节',
          published_at: '2026-12-04 12:10:00',
          published_date: '2026-12-04',
          source: '东方财富快讯',
          important: true,
          stocks: ['688981'],
          watchlist_hit: true,
        },
      ],
      total_fetched: 1,
      source: '东方财富快讯',
    },
    watchlist: {
      groups: [{ id: 'g1', name: '核心观察' }],
      group_id: null,
      group_name: '全部自选',
      total: 1,
      up: 1,
      down: 0,
      flat: 0,
      avg_change_pct: 3.66,
      items: [
        {
          symbol: '688981.SH',
          name: '中芯国际',
          asset_type: 'stock',
          price: 92.5,
          change_pct: 3.66,
          turnover_rate: 2.8,
          amount: 5e9,
          news_title: '午间产业重磅利好落地',
        },
      ],
      news_hits: 1,
    },
    intraday_volume: {
      is_intraday: true,
      elapsed_minutes: 120,
      cumulative_yi: 9000,
      projected_yi: 15000,
      progress_pct: 60,
      session_note: '当前为盘中第 120/240 分钟',
    },
    prior_chain: [],
    generated_at: '2026-12-04T12:55:00',
  })),
  reviewReportsList: vi.fn(async () => ({
    reports: [
      {
        id: 'rep_pre',
        as_of: '2026-12-04',
        slot: 'pre_open' as const,
        content: '### 1. 盘前核心定调\n外围偏暖，竞价承接良好。',
        summary: '上+0.50% | 情绪65(偏暖)',
        emotion_score: 65,
        emotion_label: '偏暖',
        created_at: '2026-12-04T09:26:00',
      },
    ],
  })),
  updateReviewSlotsSchedule: vi.fn(async (slots) => ({
    review_slots_schedule: slots.map((s: any) => ({ ...s, label: s.slot })),
    review_watchlist_group_id: 'g1',
  })),
  reviewReportSave: vi.fn(async () => ({ ok: true })),
  startReviewGeneration: vi.fn(),
}))

vi.mock('@/lib/api', async (orig) => {
  const actual = await orig<typeof import('@/lib/api')>()
  return {
    ...actual,
    api: {
      ...actual.api,
      overviewMarket: vi.fn(async () => ({
        as_of: '2026-12-04',
        indices: [{ symbol: '000001.SH', name: '上证指数', last_price: 3380, change_pct: 0.85 }],
        breadth: { total: 5000, up: 3100, down: 1700, flat: 200, up_pct: 62, down_pct: 34 },
        limit: { limit_up: 64, broken: 12, limit_down: 2, seal_rate: 84, sealed_ready: false, max_boards: 5, tiers: [] },
        amount: { total: 1.1e12, avg: 2e8 },
        emotion: { score: 66, label: '偏暖' },
        dragonTiger: vi.fn(),
      })),
      reviewContext: mocks.reviewContext,
      reviewReportsList: mocks.reviewReportsList,
      reviewReportSave: mocks.reviewReportSave,
      updateReviewSlotsSchedule: mocks.updateReviewSlotsSchedule,
      dragonTiger: vi.fn(async () => ({ state: 'source_unavailable' })),
      getMarketRecapPrompt: vi.fn(async () => ({ custom: '', default: '默认', customized: false })),
    },
  }
})

vi.mock('@/lib/useSharedQueries', () => ({
  usePreferences: () => ({
    data: {
      review_slots_schedule: [
        { slot: 'pre_open', label: '盘前竞价', enabled: true, hour: 9, minute: 26 },
        { slot: 'morning', label: '早盘定调', enabled: false, hour: 10, minute: 0 },
        { slot: 'midday', label: '午盘前瞻', enabled: true, hour: 12, minute: 55 },
        { slot: 'late_session', label: '尾盘决策', enabled: false, hour: 14, minute: 30 },
        { slot: 'post_close', label: '盘后总复盘', enabled: false, hour: 16, minute: 0 },
      ],
      review_watchlist_group_id: 'g1',
      review_push_channels: [],
      review_push_mode: 'manual',
    },
  }),
}))

vi.mock('@/lib/reviewStore', () => ({
  startReviewGeneration: mocks.startReviewGeneration,
  resetReview: vi.fn(),
  isReviewGenerating: () => false,
  cancelReviewGeneration: vi.fn(),
}))

vi.mock('@/lib/useReviewStore', () => ({
  useReviewState: () => ({ phase: 'idle', content: '', error: '', meta: null, focus: '' }),
}))

let host: HTMLDivElement
let root: Root
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.clearAllMocks()
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
})

async function renderPage() {
  await act(async () => {
    root.render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <ReviewPage />
        </QueryClientProvider>
      </MemoryRouter>,
    )
  })
  await act(async () => {
    await new Promise(r => setTimeout(r, 30))
  })
}

it('renders 5 intraday slots, live context bar, slot generation and multi-slot schedule modal', async () => {
  await renderPage()

  expect(host.textContent).toContain('封板 84% · 未修正')
  expect(host.textContent).toContain('行情 2026-12-04')
  // 1. 五个标准复盘时段均展示
  const tabs = Array.from(host.querySelectorAll('[role="tab"]')).map(el => el.textContent ?? '')
  expect(tabs).toHaveLength(5)
  expect(tabs[0]).toContain('09:26')
  expect(tabs[2]).toContain('12:55')
  expect(tabs[4]).toContain('16:00')

  // 2. 上下文卡片正确展示外围(+1.25%, 非*100)、快讯条数、自选平均(+3.66%)
  expect(host.textContent).toContain('+1.25%')
  expect(host.textContent).toContain('午间产业重磅利好落地')
  expect(host.textContent).toContain('+3.66%')

  // 3. 点击「生成午盘复盘」应携带 slot=midday 与自选联动参数
  const genBtn = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.includes('生成午盘复盘'))
  expect(genBtn).toBeTruthy()
  await act(async () => genBtn!.click())
  expect(mocks.startReviewGeneration).toHaveBeenCalledTimes(1)
  expect(mocks.startReviewGeneration.mock.calls[0][3]).toMatchObject({
    slot: 'midday',
    includeWatchlist: true,
    watchlistGroupId: 'g1',
  })

  const save = mocks.startReviewGeneration.mock.calls[0][2]
  await act(async () => save('测试报告', { as_of: '2026-12-04', slot: 'midday', seal_quality: 'uncorrected' }))
  expect(mocks.reviewReportSave).toHaveBeenCalledWith(expect.objectContaining({ seal_quality: 'uncorrected' }))

  // 4. 点击「09:26 盘前竞价」会自动打开当日已归档的盘前报告预览
  const preTab = Array.from(host.querySelectorAll('[role="tab"]'))[0] as HTMLButtonElement
  await act(async () => preTab.click())
  expect(host.textContent).toContain('外围偏暖，竞价承接良好')

  expect(host.textContent).toContain('生成时封板状态未知')
  // 5. 打开多时段定时弹窗并确认显示 5 段开关
  const schedBtn = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.includes('定时 · 2段'))
  expect(schedBtn).toBeTruthy()
  await act(async () => schedBtn!.click())
  expect(document.body.textContent).toContain('多时段自动复盘')
  expect(document.body.querySelectorAll('[role="switch"]').length).toBeGreaterThanOrEqual(5)
})

it('only counts resolved forecasts in the hit rate', async () => {
  const saved = await mocks.reviewReportsList()
  const forecasts = ['命中','命中','命中','命中','未命中','未命中','未到期','未到期','缺数据','不可验证']
  mocks.reviewReportsList.mockResolvedValueOnce({ reports: forecasts.map((state,i) => ({
    ...saved.reports[0], id: 'forecast_' + i,
    forecasts: [{ direction: '看涨', horizon: 1, versions: [{ result: { state } }] }],
  })) })
  await renderPage()
  expect(host.textContent).toContain('命中 4/6 · 已判定 6/10 · 未到期 2 · 缺数据 1 · 不可验证 1')
})
