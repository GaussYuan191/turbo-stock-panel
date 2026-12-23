// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { JournalPage } from './Page'
import { parseDraftIntoSections } from './helpers'

const mocks = vi.hoisted(() => {
  const savedEntries: Record<string, any> = {}
  return {
    savedEntries,
    journalMeta: vi.fn(async () => ({
      emotion_cycles: ['冰点', '修复', '启动', '发酵', '高潮', '分歧', '退潮', '混沌震荡'],
      mindset_options: ['冷静客观', '略显急躁', '贪婪亢奋', '恐惧犹豫', '疲惫麻木'],
      difficulty_options: ['送钱行情', '结构机会', '均衡震荡', '退潮难做', '地狱模式'],
      plan_verdict_options: [
        { id: 'pending', label: '待核验' },
        { id: 'matched', label: '符合预期' },
        { id: 'exceeded', label: '超预期' },
        { id: 'missed', label: '不及预期' },
        { id: 'untriggered', label: '未触发' },
      ],
      mistake_tags: ['追高FOMO', '卖飞主升', '扛单未止损'],
      good_tags: ['知行合一', '严守止损'],
    })),
    journalSnapshot: vi.fn(async () => ({
      trade_date: '2026-12-04',
      prev_trade_date: '2026-12-03',
      snapshot: {
        market: {
          as_of: '2026-12-04',
          indices: [{ symbol: '000001.SH', name: '上证指数', last_price: 3405.2, change_pct: 0.68 }],
          breadth: { total: 5100, up: 3100, down: 1850, flat: 150, up_pct: 60.8, median_pct: 0.55 },
          amount_total: 1.56e12,
          limit: { limit_up: 72, limit_down: 4, broken: 16, max_boards: 5, seal_rate: 81.8 },
          emotion: { score: 67, label: '偏暖' },
          top_industries: [{ name: '半导体', change_pct: 2.8 }],
          bottom_industries: [],
          top_concepts: [{ name: '国产算力', change_pct: 2.4 }],
        },
        recaps: [
          {
            id: 'r0',
            slot: 'midday',
            summary: '上午缩量震荡，算力试探回流',
            emotion_score: 54,
            emotion_label: '震荡',
            created_at: '2026-12-04T12:55:00',
            excerpt: '上午缩量震荡…',
            content: '### 1. 上午总结\n上午半日成交缩量，关注午后回流力度。',
          },
          {
            id: 'r1',
            slot: 'post_close',
            summary: '三大指数放量修复，半导体主线强化',
            emotion_score: 67,
            emotion_label: '偏暖',
            created_at: '2026-12-04T16:00:00',
            excerpt: '全天放量修复…',
            content: '### 1. 一句话定调\n全天放量修复，半导体与国产算力形成主线共振。',
          },
        ],
        holdings: [
          {
            symbol: '688981.SH',
            name: '中芯国际',
            batches: 1,
            qty: 200,
            avg_cost: 80.0,
            price: 88.0,
            day_change_pct: 3.66,
            pnl_pct: 10.0,
            unrealized_pnl: 1600,
          },
        ],
        paper_fills: [],
        watchlist: { total: 1, top_up: [{ symbol: '688981.SH', name: '中芯国际', price: 88, change_pct: 3.66 }], top_down: [] },
      },
      prev_plan_source: {
        trade_date: '2026-12-03',
        tomorrow_outlook: '若早盘放量回踩不破 5 日线可关注承接',
        tomorrow_plans: [
          { id: 'prev_1', target: '算力龙头', condition: '竞价温和高开承接有效', action: '继续持有' },
        ],
      },
      entry: null,
    })),
    journalEntries: vi.fn(async () => ({ entries: Object.values(savedEntries) })),
    journalSave: vi.fn(async (tradeDate: string, body: any) => {
      const entry = { trade_date: tradeDate, ...body, created_at: '2026-12-04T16:10:00', updated_at: '2026-12-04T16:10:00' }
      savedEntries[tradeDate] = entry
      return { ok: true, entry }
    }),
    journalDelete: vi.fn(async () => ({ ok: true })),
    journalStats: vi.fn(async () => ({
      total_entries: 1,
      window_days: 20,
      window_entries: 1,
      streak_days: 1,
      avg_discipline_score: 4,
      mistake_counts: [{ tag: '追高FOMO', count: 1, pct: 100, avg_emotion_score: 67, dates: ['2026-12-04'] }],
      good_tag_counts: [{ tag: '知行合一', count: 1, pct: 100 }],
      cycle_distribution: [{ cycle: '修复', count: 1, avg_discipline: 4 }],
      mindset_distribution: [{ mindset: '冷静客观', count: 1, avg_discipline: 4 }],
      plan_verdict_summary: { matched: 1, exceeded: 0, missed: 0, untriggered: 0, pending: 0, total: 1, hit_rate_pct: 100 },
      trend_series: [{ trade_date: '2026-12-04', discipline_score: 4, emotion_score: 67, mistake_count: 1 }],
      calendar_days: [{
        trade_date: '2026-12-04',
        title: '测试总结',
        discipline_score: 4,
        emotion_score: 67,
        emotion_label: '偏暖',
        market_cycle: '修复',
        mistake_count: 1,
        good_count: 1,
      }],
    })),
  }
})

vi.mock('@/lib/api', async () => {
  const actual = await vi.importActual<typeof import('@/lib/api')>('@/lib/api')
  return {
    ...actual,
    api: {
      ...actual.api,
      journalMeta: mocks.journalMeta,
      journalSnapshot: mocks.journalSnapshot,
      journalEntries: mocks.journalEntries,
      journalSave: mocks.journalSave,
      journalDelete: mocks.journalDelete,
      journalStats: mocks.journalStats,
    },
  }
})

let container: HTMLDivElement
let root: Root

async function flush() {
  await act(async () => { await vi.advanceTimersByTimeAsync(10) })
}

beforeEach(() => {
  vi.useFakeTimers()
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  mocks.journalSave.mockClear()
})

afterEach(async () => {
  await act(async () => {
    root.unmount()
  })
  container.remove()
  vi.useRealTimers()
})

function renderJournal() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  act(() => {
    root.render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/journal']}>
          <JournalPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  })
}

describe('Journal helpers & page', () => {
  it('parses AI 4-section draft and extracts If-Then plans', () => {
    const sample = `
## 1. 今日盘面与情绪周期定性
指数缩量修复，情绪分 67。

## 2. 今日操作与持仓归因
持有核心，未乱动。

## 3. 得失与错题反思
忍住未追高。

## 4. 明日推演与 If-Then 预案
- 若明日早盘放量突破前高，则继续持有待涨
- 若开盘直接放量走弱，则先减仓一半控回撤
`
    const parsed = parseDraftIntoSections(sample)
    expect(parsed.sections.market_read).toContain('指数缩量修复')
    expect(parsed.sections.trade_attribution).toContain('持有核心')
    expect(parsed.sections.lessons).toContain('忍住未追高')
    expect(parsed.extractedPlans).toHaveLength(2)
    expect(parsed.extractedPlans[0].condition).toContain('早盘放量突破前高')
    expect(parsed.extractedPlans[0].action).toContain('继续持有待涨')
  })

  it('renders objective snapshot, verifies prev plan, tags behavior, saves entry, and switches to calendar/analytics', async () => {
    renderJournal()
    await flush()

    expect(container.textContent).toContain('客观行情底稿')
    expect(container.textContent).toContain('+0.68%')
    expect(container.textContent).toContain('半导体')
    expect(container.textContent).toContain('今日 AI 复盘参考')
    expect(container.textContent).toContain('全天放量修复，半导体与国产算力形成主线共振')

    // 切换时段查看 12:55 午盘 AI 复盘参考
    const middayRefBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent === '12:55 午盘')
    expect(middayRefBtn).toBeTruthy()
    await act(async () => {
      middayRefBtn!.click()
    })
    expect(container.textContent).toContain('上午半日成交缩量，关注午后回流力度')

    // 引用摘要到第 1 段
    const quoteBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('引用摘要到第1段'))
    expect(quoteBtn).toBeTruthy()
    await act(async () => {
      quoteBtn!.click()
    })
    const textareas = Array.from(container.querySelectorAll('textarea'))
    expect(textareas[0]?.value).toContain('【参考 12:55 午盘 AI复盘】上午缩量震荡，算力试探回流')

    expect(container.textContent).toContain('昨日预案 → 今日验真')
    expect(container.textContent).toContain('竞价温和高开承接有效')

    // 标记前日计划为「符合预期」
    const matchBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent === '符合预期')
    expect(matchBtn).toBeTruthy()
    await act(async () => {
      matchBtn!.click()
    })

    // 选择标签与填写标题
    const tagBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent === '知行合一')
    expect(tagBtn).toBeTruthy()
    await act(async () => {
      tagBtn!.click()
    })

    const addPlanBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('添加 If-Then 预案'))
    await act(async () => {
      addPlanBtn!.click()
    })

    // 点击保存
    const saveBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('保存总结'))
    expect(saveBtn).toBeTruthy()
    await act(async () => {
      saveBtn!.click()
    })
    await flush()

    expect(mocks.journalSave).toHaveBeenCalledTimes(1)
    const [savedDate, savedBody] = mocks.journalSave.mock.calls[0]
    expect(savedDate).toBe('2026-12-04')
    expect(savedBody.behavior_tags).toContain('知行合一')
    expect(savedBody.prev_plan_verdicts[0].verdict).toBe('matched')

    // 切到交易日历与行为体检页
    const calBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('交易日历'))
    await act(async () => {
      calBtn!.click()
    })
    expect(container.textContent).toContain('交易复盘日历')

    const statBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent?.includes('行为体检'))
    await act(async () => {
      statBtn!.click()
    })
    expect(container.textContent).toContain('高频失误榜 × 市场情绪交叉关联')
    expect(container.textContent).toContain('追高FOMO')
  })
})
