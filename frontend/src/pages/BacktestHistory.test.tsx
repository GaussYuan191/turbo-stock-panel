// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, type HistoryBacktestResult } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { hydrateHistoryBacktestResult } from '@/lib/historyBacktestTask'
import { BacktestHistory } from './BacktestHistory'

vi.mock('@/lib/useSharedQueries', () => ({
  useDataStatus: () => ({}),
  useDailyIntegrity: () => ({}),
}))
vi.mock('@/pages/backtest/components/TradeKlineModal', () => ({ TradeKlineModal: () => null }))
vi.mock('@/pages/backtest/components/PicksSymbolKlineModal', () => ({ PicksSymbolKlineModal: () => null }))

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
let root: Root
let host: HTMLDivElement

function DetailFilter() {
  const { state } = useLocation()
  return <output>{JSON.stringify(state?.loadCandidate?.config)}</output>
}

function button(text: string) {
  return [...host.querySelectorAll('button')].find(el => el.textContent === text)!
}

const sample = {
  config: {},
  summary: {},
  items: [{
    strategy_name: '示例突破', strategy_id: 'breakout', status: 'ok',
    period_returns: {}, stats: { annual_return: 0.12, trading_days: 720 }, trades: [], stocks: [],
  }],
} as unknown as HistoryBacktestResult

beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  vi.spyOn(api, 'screenerStrategies').mockResolvedValue({ presets: [], load_errors: [], legacy_migration: undefined })
  client.setQueryData(QK.screenerStrategies('stock', '1d'), {
    presets: [{ id: 'breakout', name: '突破' }, { id: 'old', name: '旧策略', library: { archived: true } }],
  })
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({ detail: '回测请求失败' }) })))
  client.setQueryData(['history-backtest-caches'], { items: [
    { cache_key: 'style', config: { match_regime_label: true } },
    { cache_key: 'legacy', config: {} },
  ] })
  hydrateHistoryBacktestResult(sample)
  await act(async () => root.render(
    <MemoryRouter><QueryClientProvider client={client}><BacktestHistory /><DetailFilter /></QueryClientProvider></MemoryRouter>,
  ))
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('风格开仓和手动环境互斥，默认只发送在用策略', async () => {
  const style = host.querySelector<HTMLInputElement>('input[type=checkbox]')!
  expect(style?.checked).toBe(false)
  expect(host.textContent).toContain('年化 +12.00%')
  await act(async () => button('高级条件').click())
  await act(async () => button('强势').click())
  await act(async () => style.click())
  expect(button('强势').disabled).toBe(true)
  expect(host.querySelector<HTMLInputElement>('[placeholder="最低环境分"]')!.disabled).toBe(true)
  expect(host.textContent).toContain('请重新回测')
  await act(async () => button('开始回测').click())
  const query = new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]), 'http://localhost').searchParams
  expect(query.get('match_regime_label')).toBe('true')
  expect(query.get('strategy_ids')).toBe('breakout')
  expect(query.has('regime_filter')).toBe(false)
  await act(async () => button('恢复默认').click())
  expect(style.checked).toBe(false)
  expect(button('强势').disabled).toBe(false)
})

it('手动过滤失败后不再显示前一轮收益', async () => {
  await act(async () => button('高级条件').click())
  await act(async () => button('强势').click())
  await act(async () => button('开始回测').click())
  const query = new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]), 'http://localhost').searchParams
  expect(query.has('match_regime_label')).toBe(false)
  expect(query.get('regime_filter')).toBe(JSON.stringify({ states: ['strong'] }))
  expect(host.textContent).toContain('回测请求失败')
  expect(host.textContent).not.toContain('示例突破')
})

it('缓存按实际配置回填，详情继承单项环境，旧缓存不继承风格过滤', async () => {
  const style = host.querySelector<HTMLInputElement>('input[type=checkbox]')!
  const states = ['strong', 'lean_strong']
  vi.spyOn(api, 'historyBacktestCacheLoad').mockResolvedValueOnce({
    ...sample, config: { match_regime_label: true, price_basis: 'hfq' },
    items: [{ ...sample.items[0], matched_regime_states: states, stats: { annual_return: 0.37, trading_days: 2 } }],
  }).mockResolvedValueOnce(sample)
  const entries = host.querySelectorAll<HTMLElement>('[role=button][title^=点击秒加载]')
  expect(entries[0].textContent).toContain('风格过滤')
  await act(async () => entries[0].click())
  expect(style.checked).toBe(true)
  expect(host.textContent).toContain('强势 / 偏强')
  expect(host.textContent).not.toContain('年化 +37.00%')
  await act(async () => host.querySelector<HTMLAnchorElement>('a[href="/backtest"]')!.click())
  expect(JSON.parse(host.querySelector('output')!.textContent!)).toMatchObject({
    strategy_id: 'breakout', regime_filter: { states }, price_basis: 'hfq',
  })
  await act(async () => entries[1].click())
  expect(style.checked).toBe(false)
  expect(host.textContent).not.toContain('强势 / 偏强')
})

it('策略列表加载中、失败或为空都不能以空范围开始或强制重算', async () => {
  let rejectLoad!: (err: Error) => void
  vi.mocked(api.screenerStrategies).mockImplementationOnce(() => new Promise((_, reject) => { rejectLoad = reject }))
  const assertBlocked = () => {
    for (const label of ['开始回测', '强制重算']) {
      expect(button(label).disabled).toBe(true)
      button(label).click()
    }
    expect(fetch).not.toHaveBeenCalled()
  }
  await act(async () => button('ETF').click())
  assertBlocked()
  await act(async () => {
    rejectLoad(new Error('暂不可用'))
    await new Promise(resolve => setTimeout(resolve, 10))
  })
  expect(host.textContent).toContain('策略列表加载失败')
  assertBlocked()
  await act(async () => {
    button('重试').click()
    await new Promise(resolve => setTimeout(resolve, 10))
  })
  expect(host.textContent).toContain('暂无可回测的日线策略')
  assertBlocked()
})

it('仅有归档时需显式勾选含已归档，发送实际名单', async () => {
  client.setQueryData(QK.screenerStrategies('etf', '1d'), {
    presets: [{ id: 'old', name: '旧策略', library: { archived: true } }],
  })
  await act(async () => button('ETF').click())
  expect(button('强制重算').disabled).toBe(true)
  await act(async () => button('在用日线策略 (0)').click())
  const archived = [...host.querySelectorAll('label')].find(el => el.textContent?.includes('含已归档'))!
  await act(async () => archived.querySelector('input')!.click())
  expect(button('开始回测').disabled).toBe(false)
  await act(async () => button('开始回测').click())
  const query = new URL(String(vi.mocked(fetch).mock.calls.at(-1)![0]), 'http://localhost').searchParams
  expect(query.get('strategy_ids')).toBe('old')
})

it('全量结果显示按退出日聚合的样本口径，旧缓存也不显示年化和期间金额', async () => {
  await act(async () => hydrateHistoryBacktestResult({
    ...sample, config: { mode: 'full' }, items: [{
      ...sample.items[0],
      period_returns: { as_of: null, day: {
        return: 0.02, pnl: 5210, base_equity: 1, end_equity: 1.02, start_date: '2026-10-19', end_date: '2026-10-19',
      }, week: null, month: null },
    }],
  }))
  expect(host.textContent).toContain('按退出日')
  expect(host.textContent).toContain('样本收益')
  expect(host.textContent).not.toContain('年化 +12.00%')
  expect(host.textContent).not.toContain('5210')
  expect(host.textContent).toContain('+2.00%')
})
