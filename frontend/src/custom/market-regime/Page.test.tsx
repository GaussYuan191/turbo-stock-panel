// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, type RegimeRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { Suspense } from 'react'
import extension from './extension'
import BoardLeaders from '../research-flow/BoardLeaders'
import { Regime } from './Page'
import PhaseWidget from './PhaseWidget'
import { persistence, phaseWindow } from './historyMetrics'
import type { MainlineRow } from '@/lib/api'

const fixtures = vi.hoisted(() => ({
  charts: [] as { dom: HTMLElement; option: any; disposed: boolean; resize: ReturnType<typeof vi.fn>; setOption: ReturnType<typeof vi.fn> }[],
  resizes: [] as (() => void)[],
}))

vi.mock('echarts', () => ({
  init: (dom: HTMLElement) => {
    const instance = {
      dom, option: null as any, disposed: false,
      resize: vi.fn(),
      setOption: vi.fn((option: any) => {
        instance.option = { ...option, legend: { ...option.legend, selected: { ...option.legend?.selected } } }
      }),
      dispose: () => { instance.disposed = true },
      isDisposed: () => instance.disposed,
      getDom: () => dom,
      getZr: () => instance.disposed ? null : { on: vi.fn(), off: vi.fn() },
    }
    fixtures.charts.push(instance)
    return instance
  },
}))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))

const rows: RegimeRow[] = ['2026-10-26', '2026-10-27', '2026-10-28', '2026-10-29', '2026-10-30'].map((date, index) => ({
  date, state: index < 2 ? 'strong' : 'weak', score: index < 2 ? 80 : 6,
  limit_up: 47, limit_down: 10, broken_limit: 12, max_consecutive: 5, seal_rate: .7,
  up_count: 1000, down_count: 4000, up_ratio: .2, index_pct: -.01,
  above_ma20_pct: .3, total_amount: 100000, avg_turnover: .02,
  profit_score: 0, speculation_score: 17, resilience_score: 0, trend_score: 10,
  phase: 'repair', first_board: 38, ge2_count: 9, promo_rate: .23,
  promo_pool: 39, ladder_completeness: .75,
}))

let host: HTMLDivElement
let root: Root
let client: QueryClient

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  fixtures.charts.length = 0
  fixtures.resizes.length = 0
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: ResizeObserverCallback) { fixtures.resizes.push(() => callback([], this as unknown as ResizeObserver)) }
    observe() {}
    unobserve() {}
    disconnect() {}
  })
  vi.spyOn(api, 'regimeHistory').mockResolvedValue({ rows, total: rows.length })
  vi.spyOn(api, 'regimeCoverage').mockResolvedValue({ rows: 5, earliest_date: rows[0].date, latest_date: rows[4].date })
  vi.spyOn(api, 'regimeStates').mockResolvedValue({ days: 5, distribution: [
    { state: 'strong', label: '强势', count: 2, pct: 40 }, { state: 'weak', label: '弱势', count: 3, pct: 60 },
  ] })
  vi.spyOn(api, 'regimeMainlineMetrics').mockResolvedValue({ as_of: '2026-10-30', kind: 'concept',
    items: { 甲: { relative_pp: -1.5, amount_share: .023, valid_returns: 4 } } })
  vi.spyOn(api, 'regimePhases').mockResolvedValue({ segments: [], total: 0 })
  vi.spyOn(api, 'regimeMainline').mockResolvedValue({ rows: [], leaders: [], membership_note: '', filter: { min_members: 4, max_members: 600, blacklist: [], exclude_st: true } })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } })
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function settle() { await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)) }) }
async function render() {
  await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}><Regime /></QueryClientProvider></MemoryRouter>))
  await settle()
}
async function click(text: string) {
  const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(el => el.textContent?.trim() === text)
  expect(button).toBeTruthy()
  await act(async () => button!.click())
  await settle()
}
const panel = () => host.querySelector<HTMLElement>('[role="tabpanel"]:not([hidden])')!
const trendChart = () => fixtures.charts.find(chart => chart.option?.series?.some((series: any) => series.name === '综合分') && !chart.disposed)!

it('当前状态与分布直接显示真实数值, 切换范围同步刷新原有查询', async () => {
  await render()
  expect(panel().querySelector('[aria-label="综合分 6，满分 100"]')).not.toBeNull()
  const distribution = panel().querySelector('[aria-label="历史环境状态分布"]')!
  expect(distribution.textContent).toContain('2 天40.0%')
  expect(distribution.textContent).toContain('3 天60.0%')
  const ring = fixtures.charts.find(chart => chart.option?.series?.some((series: any) => series.type === 'pie'))
  expect(ring?.option.series[0].data.map((item: { value: number }) => item.value)).toEqual([2, 3])
  await click('2年')
  expect(api.regimeHistory).toHaveBeenLastCalledWith(undefined, undefined, 500)
  expect(api.regimeStates).toHaveBeenLastCalledWith(500)
})

it('键盘切换页签后保留图例选择和图表窗口', async () => {
  await render()
  const chart = trendChart()
  chart.option.legend.selected.赚钱 = true
  const writes = chart.setOption.mock.calls.length
  const overview = host.querySelector<HTMLButtonElement>('#regime-tab-regime')!
  await act(async () => overview.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
  await settle()
  expect(panel().id).toBe('regime-panel-phase')
  expect(document.activeElement?.id).toBe('regime-tab-phase')
  await act(async () => document.activeElement?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true })))
  await settle()
  expect(panel().id).toBe('regime-panel-regime')
  expect(chart.setOption).toHaveBeenCalledTimes(writes)
  expect(chart.option.legend.selected.赚钱).toBe(true)
})

it('阶段和主线统计跟随主图的真实交易日范围, 不混入全部历史', async () => {
  const older = { ...rows[0], date: '2025-10-24' }
  vi.mocked(api.regimeHistory).mockImplementation(async (_start, _end, limit) => ({
    rows: limit === 500 ? [older, ...rows] : rows, total: limit === 500 ? 6 : 5,
  }))
  await render()
  expect(api.regimePhases).toHaveBeenLastCalledWith('2026-10-26', '2026-10-30')
  expect(api.regimeMainline).toHaveBeenLastCalledWith('2026-10-26', '2026-10-30', 10, 'concept')
  await click('2年')
  expect(api.regimePhases).toHaveBeenLastCalledWith('2025-10-24', '2026-10-30')
  expect(api.regimeMainline).toHaveBeenLastCalledWith('2025-10-24', '2026-10-30', 10, 'concept')
  expect(vi.mocked(api.regimePhases).mock.calls.every(([start, end]) => start != null && end != null)).toBe(true)
})

it('自定义范围仍按交易日提交, 日历展开可收回', async () => {
  await render()
  await click('自定义')
  const input = document.querySelector<HTMLInputElement>('[aria-label="自定义交易日天数"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '90')
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await click('应用')
  expect(api.regimeHistory).toHaveBeenLastCalledWith(undefined, undefined, 90)
  expect(api.regimeStates).toHaveBeenLastCalledWith(90)
  await click('展开全部月份')
  expect(panel().querySelector('[aria-controls="regime-calendar"]')?.getAttribute('aria-expanded')).toBe('true')
  await click('收起月份')
  expect(panel().querySelector('[aria-controls="regime-calendar"]')?.getAttribute('aria-expanded')).toBe('false')
})

it('综合分和四维保持 0–100 左轴, 涨停数使用独立数量轴', async () => {
  await render()
  const option = trendChart().option
  expect(option.yAxis[0]).toMatchObject({ min: 0, max: 100, position: 'left' })
  const series = option.series as { name: string; data: number[]; yAxisIndex: number }[]
  expect(series.find(item => item.name === '综合分')).toMatchObject({ data: rows.map(row => row.score), yAxisIndex: 0 })
  expect(series.find(item => item.name === '涨停数')).toMatchObject({ data: rows.map(row => row.limit_up), yAxisIndex: 1 })
  expect(series.filter(item => item.name !== '涨停数').every(item => item.yAxisIndex === 0)).toBe(true)
})

it('容器尺寸变化触发图表重排, 空数据后重新挂载不引用已销毁实例', async () => {
  await render()
  const chart = trendChart()
  const before = chart.resize.mock.calls.length
  await act(async () => fixtures.resizes.forEach(resize => resize()))
  expect(chart.resize.mock.calls.length).toBeGreaterThan(before)
  await act(async () => client.setQueryData(QK.regimeHistory({ limit: 250 }), { rows: [], total: 0 }))
  await settle()
  expect(chart.disposed).toBe(true)
  await act(async () => client.setQueryData(QK.regimeHistory({ limit: 250 }), { rows, total: rows.length }))
  await settle()
  expect(trendChart()).not.toBe(chart)
  expect(panel().querySelector('[aria-label="综合分 6，满分 100"]')).not.toBeNull()
})

it('旧数据缺少最新阶段时给出缺失说明, 不默认显示修复阶段', async () => {
  vi.mocked(api.regimeHistory).mockResolvedValue({ rows: rows.map((row, index) => ({ ...row, phase: index === 4 ? null : row.phase })), total: 5 })
  await render()
  await click('情绪周期')
  expect(panel().textContent).toContain('最新交易日暂无情绪阶段数据')
  expect(panel().querySelector('[aria-label="当前情绪阶段"]')).toBeNull()
})

it.each(['loading', 'empty', 'error'] as const)('加载状态 %s 有明确反馈与恢复入口', async state => {
  if (state === 'loading') vi.mocked(api.regimeHistory).mockImplementation(() => new Promise(() => {}))
  if (state === 'empty') vi.mocked(api.regimeHistory).mockResolvedValue({ rows: [], total: 0 })
  if (state === 'error') vi.mocked(api.regimeHistory).mockRejectedValue(new Error('离线'))
  await render()
  if (state === 'loading') expect(panel().querySelector('[role="status"]')?.getAttribute('aria-label')).toBe('正在加载市场环境')
  if (state === 'empty') expect(panel().textContent).toContain('暂无环境数据')
  if (state === 'error') {
    expect(panel().querySelector('[role="alert"]')?.textContent).toContain('环境数据加载失败')
    vi.mocked(api.regimeHistory).mockResolvedValue({ rows, total: 5 })
    await click('重新加载')
    expect(panel().querySelector('[aria-label="综合分 6，满分 100"]')).not.toBeNull()
  }
})

it('支持选择截止日期联动刷新时序与状态分布, 并可一键回到最新', async () => {
  vi.mocked(api.regimeHistory).mockImplementation(async (_start, end) => ({
    rows: end ? rows.filter(r => r.date <= end) : rows,
    total: end ? rows.filter(r => r.date <= end).length : rows.length,
  }))
  await render()
  expect(host.querySelector('header time')?.textContent).toBe('2026-10-30')

  await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="截止交易日"]')!.click())
  const pick = document.querySelector<HTMLButtonElement>('[data-date-picker-popup="true"] button[data-date="2026-10-27"]')!
  await act(async () => pick.click())
  await settle()

  expect(api.regimeHistory).toHaveBeenLastCalledWith(undefined, '2026-10-27', 250)
  expect(api.regimeStates).toHaveBeenLastCalledWith(250, '2026-10-27')
  expect(host.querySelector('header time')?.textContent).toBe('2026-10-27')

  await click('最新')
  expect(host.querySelector('header time')?.textContent).toBe('2026-10-30')
  expect(panel().querySelector('[aria-label="综合分 6，满分 100"]')).not.toBeNull()
})

it('检测到市场环境落后于最新日线时自动触发一次增量补算', async () => {
  vi.mocked(api.regimeCoverage).mockResolvedValue({
    rows: 5,
    earliest_date: rows[0].date,
    latest_date: '2026-10-30',
    enriched_latest_date: '2026-11-03',
  })
  const recompute = vi.spyOn(api, 'regimeRecompute').mockResolvedValue({ ok: true, computed: 2 })
  await render()
  expect(recompute).toHaveBeenCalledExactlyOnceWith(undefined, undefined, true)
})

it('看板限制在截止日之前，短历史与缺少晋级率保留未知', async () => {
  vi.mocked(api.regimeHistory).mockResolvedValue({ rows: rows.map(r => ({ ...r, promo_rate: null })), total: 5 })
  await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}>
    <PhaseWidget asOf="2026-10-28" />
  </QueryClientProvider></MemoryRouter>))
  await settle()
  expect(api.regimeHistory).toHaveBeenCalledWith(undefined, '2026-10-28', 250)
  expect(host.textContent).toContain('至少 3 天')
  expect(host.textContent).toContain('75%')
  expect(host.textContent).not.toContain('2026-10-30')
  expect(host.querySelectorAll('a[href^="/regime?phaseDate="]')).toHaveLength(3)
  expect(host.querySelectorAll('nav a')).toHaveLength(5)
  expect(host.querySelector('a[href^="/research/trend-events?date="]')).toBeTruthy()
  expect(host.querySelector('a[href="/regime?phaseDate=2026-10-28"]')).toBeTruthy()
  expect(host.textContent).toContain('晋级率—')
})

it('阶段天数跨越 20 日窗口，切换后重新计数', () => {
  const series = Array.from({ length: 24 }, (_, i) => ({ ...rows[0], date: String(i), phase: i === 0 ? 'ice' as const : 'repair' as const }))
  const days = phaseWindow(series)
  expect(days).toHaveLength(20)
  expect(days.at(-1)).toMatchObject({ streak: 23, lowerBound: false })
})

it('前十缺榜、掉榜、龙头变化及回看截断', () => {
  const entry = (i: number, member: string, leader: string) => ({
    member, date: rows[i].date, leader_symbol: leader, rank: 1, rungs_filled: i,
  } as MainlineRow)
  const series = [entry(0, '甲', 'A'), entry(1, '乙', 'B'), entry(3, '甲', 'C'), entry(4, '甲', 'D')]
  const [last] = persistence(rows, series, rows[4].date)
  expect(last).toMatchObject({ streak: 2, lowerBound: true, previous: { leader_symbol: 'C' } })
  expect(last.windows).toEqual(['2/2', '3/4', '3/4'])
  expect(persistence(rows, series, rows[2].date)).toEqual([])
  expect(persistence(rows, series, rows[1].date)[0]).toMatchObject({ streak: 1, lowerBound: false, previous: undefined })
})

it('历史页请求止于选定日期，展示连续上榜、换龙头与成分说明', async () => {
  const result = await api.regimeMainline()
  vi.mocked(api.regimeMainline).mockResolvedValue({ ...result, membership_note: '当前成分回看存在偏差',
    rows: rows.map((r, i) => ({ date: r.date, rank: 1, member: '甲', leader_symbol: i === 4 ? 'B' : 'A', rungs_filled: i } as MainlineRow)) })
  await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}>
    <Regime phaseDate="2026-10-30" />
  </QueryClientProvider></MemoryRouter>))
  await settle()
  await settle()
  expect(api.regimeHistory).toHaveBeenCalledWith(undefined, '2026-10-30', 250)
  expect(panel().textContent).toContain('当前成分回看存在偏差')
  const table = panel().querySelector('[aria-label="主线持续性"]')
  await settle()
  expect(api.regimeMainlineMetrics).toHaveBeenCalledWith('concept', '2026-10-30', ['甲'])
  expect(table?.textContent).toContain('-1.50 个百分点')
  expect(table?.textContent).toContain('2.30%')
  expect(table?.textContent).toContain('A →B')
  expect(table?.textContent).toContain('3 → 4')
  expect(table?.querySelector('a')?.getAttribute('href')).toBe('/research/board-leaders?date=2026-10-30')
})

it('看板日期链接通过实际扩展路由联动当日连板龙头', async () => {
  const Page = extension.routes![0].component
  const day = rows[4].date
  const ladder = vi.spyOn(api, 'limitLadder').mockRejectedValue(new Error('offline'))
  await act(async () => root.render(<MemoryRouter><QueryClientProvider client={client}>
    <Suspense fallback={null}><Routes>
      <Route path="/" element={<PhaseWidget asOf={day} />} />
      <Route path="/regime" element={<Page />} />
      <Route path="/research/board-leaders" element={<BoardLeaders />} />
    </Routes></Suspense>
  </QueryClientProvider></MemoryRouter>))
  await settle()
  const follow = async (url: string) => {
    const link = host.querySelector<HTMLAnchorElement>(`a[href="${url}"]`)
    expect(link).toBeTruthy()
    await act(async () => link!.click())
    await settle()
    await settle()
  }
  await follow('/regime?phaseDate=' + day)
  expect(panel().id).toBe('regime-panel-phase')
  expect(api.regimeStates).toHaveBeenCalledWith(250, day)
  expect(panel().textContent).toContain('当日没有可用榜单')
  await follow('/research/board-leaders?date=' + day)
  expect(ladder).toHaveBeenCalledWith(day, undefined, 'up')
  expect(host.textContent).toContain('梯队读取失败')
})
