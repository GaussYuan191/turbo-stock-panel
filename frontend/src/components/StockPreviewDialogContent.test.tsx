// @vitest-environment jsdom
import { act, lazy } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { QK } from '@/lib/queryKeys'
import { klineDateRange } from '@/lib/kline'
import type { Preferences } from '@/lib/api'
import type { KlinePeriod } from '@/lib/kline-periods'
import type { ColumnConfig } from '@/lib/stock-info-fields'
import type { FrontendSlotContextMap, FrontendSlotRegistration } from '@/extensions/types'
import type { Props } from './StockPreviewDialogContent'

vi.mock('./StockPanel', () => ({
  StockPanel: ({
    symbol, dateRange, infoBarOnly, customIndicators, visibleBars, onCustomizeInfoBar, showInfoBarCustomizer, period,
  }: {
    symbol: string
    dateRange: { start: string }
    infoBarOnly?: boolean
    customIndicators?: boolean
    visibleBars?: number | 'all'
    onCustomizeInfoBar?: () => void
    showInfoBarCustomizer?: boolean
    period?: KlinePeriod
  }) => (
    <>
      {infoBarOnly ? <span>行情</span> : (
        <span data-custom-indicators={!!customIndicators} data-visible-bars={visibleBars} data-period={period}>日线 {symbol} {dateRange.start}</span>
      )}
      {showInfoBarCustomizer !== false && onCustomizeInfoBar && (
        <button type="button" aria-label="自定义信息条" onClick={onCustomizeInfoBar} />
      )}
    </>
  ),
}))
vi.mock('./monitor/RuleEditor', () => ({ RuleEditor: () => null }))

const first = { symbol: '600000.SH', name: '浦发银行' }
const second = { symbol: '000001.SZ' }
let host: HTMLDivElement, root: Root, client: QueryClient

function LocationState() {
  const location = useLocation()
  return <output>{location.pathname}{location.search} {location.state?.name}</output>
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  localStorage.clear()
  client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } })
  client.setQueryData(QK.watchlist, { symbols: [] })
  client.setQueryData(QK.monitorRules, { rules: [] })
  client.setQueryData(QK.customSignals, { signals: [] })
  client.setQueryData(QK.preferences, {})
})

afterEach(() => {
  act(() => root.unmount())
  client.clear()
  host.remove()
  vi.restoreAllMocks()
  vi.resetModules()
})

async function setup(slots: FrontendSlotRegistration[] = [], onClose = () => {}) {
  const registry = await import('@/extensions/registry')
  await registry.loadFrontendExtensions({
    example: async () => ({ default: {
      id: 'example', apiVersion: 1, slots,
      routes: [{ id: 'stock-analysis', path: '/stock-analysis', component: lazy(async () => ({ default: () => null })) }],
    } }),
  })
  registry.finalizeFrontendExtensions(new Set())
  expect(registry.getFrontendExtensionLoadErrors()).toEqual([])
  const { StockPreviewDialogContent } = await import('./StockPreviewDialogContent')
  const render = (stock: Pick<Props, 'symbol' | 'name'>) => {
    root.render(<QueryClientProvider client={client}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <LocationState />
        <StockPreviewDialogContent {...stock} onClose={onClose} navList={[first, second]}
          onNavigate={(symbol, name) => render({ symbol, name })} />
      </MemoryRouter>
    </QueryClientProvider>)
  }
  await act(async () => render(first))
  return (stock: Pick<Props, 'symbol' | 'name'>) => act(async () => render(stock))
}

function button(label: string) {
  const match = [...host.querySelectorAll('button')].find(el => el.textContent?.trim() === label || el.title === label)
  if (!match) throw new Error(`找不到按钮 ${label}`)
  return match
}

function click(label: string) {
  act(() => button(label).click())
}

function tabs() {
  return [...host.querySelectorAll('[role=tab]')].map(el => el.textContent)
}

function panel() {
  return host.querySelector<HTMLElement>('[role=tabpanel]')!
}

const chartTabs = ['日 K', '周 K', '月 K', '年 K', '30 分钟', '5 分钟', '消息']

it('个股分析入口携带当前股票并关闭详情', async () => {
  const close = vi.fn()
  await setup([], close)
  const link = host.querySelector<HTMLAnchorElement>('a[href="/stock-analysis?symbol=600000.SH"]')!
  expect(link.textContent?.trim()).toBe('个股分析')
  await act(async () => link.click())
  expect(close).toHaveBeenCalledOnce()
  expect(host.querySelector('output')?.textContent).toBe('/stock-analysis?symbol=600000.SH 浦发银行')
})

it('消息按钮切换到消息区域并支持返回图表', async () => {
  const { api } = await import('@/lib/api')
  let measuredHeight = 680
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(() => measuredHeight)
  vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ tickflow_tier: 'none', capabilities: [] })
  client.setQueryData(QK.capabilityMatrix, { capabilities: [{ id: 'stock_messages', usable: false }] })
  await setup()
  measuredHeight = 740
  click('周 K')
  click('消息')
  expect(button('消息').getAttribute('aria-selected')).toBe('true')
  const dialog = host.querySelector<HTMLElement>('[aria-label="600000.SH 个股详情"]')!
  expect(dialog.style.minHeight).toContain('680px')
  expect(dialog.style.height).toContain('740px')
  expect(panel().className).toContain('overflow-hidden')
  expect(panel().textContent).toContain('个股消息数据源不可用')
  click('日 K')
  expect(panel().textContent).toContain(klineDateRange().start)
  click('周 K')
  expect(dialog.style.minHeight).toContain('740px')
  expect(dialog.style.height).toBe('')
})

it('K 线周期切换和刷新保留，顶部没有分时周期', async () => {
  await setup()
  const invalidate = vi.spyOn(client, 'invalidateQueries')
  expect(tabs()).toEqual(chartTabs)
  expect(button('日 K').getAttribute('aria-selected')).toBe('true')
  expect(host.textContent).not.toContain('半年')
  expect(host.textContent).not.toContain('1年')
  expect(panel().textContent).toContain(klineDateRange().start)
  const daily = panel().textContent
  expect(daily).toContain('日线 600000.SH')
  click('刷新')
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['kline', first.symbol] })
  for (const [label, period] of [['周 K', 'week'], ['月 K', 'month'], ['年 K', 'year'], ['30 分钟', '30m'], ['5 分钟', '5m']]) {
    click(label)
    expect(button(label).getAttribute('aria-selected')).toBe('true')
    expect(panel().querySelector('[data-period]')?.getAttribute('data-period')).toBe(period)
  }
  click('刷新')
  expect(invalidate).toHaveBeenCalledWith({ queryKey: ['kline-period', first.symbol, '5m', klineDateRange().end, klineDateRange().start] })
  expect(tabs()).not.toContain('分时')
  expect(host.querySelector('[aria-label="分时周期"]')).toBeNull()
  click('日 K')
  expect(panel().textContent).toBe(daily)
})

it('个股详情默认近一年，应用有效日期后切股保留范围', async () => {
  const render = await setup()
  const setDate = (label: string, value: string) => {
    const field = host.querySelector<HTMLInputElement>(`[aria-label="${label}"]`)!
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value)
      field.dispatchEvent(new Event('input', { bubbles: true }))
    })
  }
  expect(panel().textContent).toContain(klineDateRange().start)
  expect(panel().querySelector('[data-visible-bars]')?.getAttribute('data-visible-bars')).toBe('60')
  setDate('K 线结束日期', '2021-12-31')
  expect(button('应用').disabled).toBe(true)
  setDate('K 线开始日期', '2021-01-01')
  expect(panel().textContent).toContain(klineDateRange().start)
  click('应用')
  await render(second)
  expect(panel().textContent).toContain('2021-01-01')
  expect(panel().textContent).toContain(second.symbol)
  click('近一年')
  expect(panel().textContent).toContain(klineDateRange().start)
})

it('在默认配置中保存首屏根数，失败保留草稿且加载区间不变', async () => {
  const { api } = await import('@/lib/api')
  vi.spyOn(api, 'preferences').mockImplementation(async () => client.getQueryData<Preferences>(QK.preferences)!)
  const save = vi.spyOn(api, 'updateStockPreviewDailyBars')
    .mockRejectedValueOnce(new Error('请重试'))
    .mockResolvedValue({ stock_preview_daily_bars: 85 })
  await setup()
  const display = () => panel().querySelector('[data-visible-bars]')?.getAttribute('data-visible-bars')
  const dialog = () => host.querySelector('[role="dialog"][aria-label="默认配置"]')
  const field = () => dialog()!.querySelector('input')!
  const initial = panel().textContent

  click('默认配置')
  expect(field().value).toBe('60')
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field(), '85')
    field().dispatchEvent(new Event('input', { bubbles: true }))
  })
  await act(async () => button('保存').click())
  expect(save).toHaveBeenCalledWith(85, expect.anything())
  await vi.waitFor(async () => {
    await act(async () => {})
    expect(dialog()!.querySelector('[role="alert"]')?.textContent).toBe('请重试')
  })
  expect(field().value).toBe('85')
  expect(display()).toBe('60')

  await act(async () => button('保存').click())
  expect(save).toHaveBeenLastCalledWith(85, expect.anything())
  await vi.waitFor(async () => {
    await act(async () => {})
    expect(dialog()).toBeNull()
    expect(display()).toBe('85')
  })
  expect(panel().textContent).toBe(initial)
  click('默认配置')
  expect(field().value).toBe('85')
  await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
  expect(dialog()).toBeNull()
  expect(panel().textContent).toBe(initial)
})

it('日 K 和周 K 的信息条可以直接打开扩展字段编辑器', async () => {
  client.setQueryData(QK.extDataSchemaAll, { items: [] })
  await setup()
  const dialog = () => host.querySelector('[role="dialog"][aria-label="信息条指标"]')

  for (const view of ['日 K', '周 K']) {
    click(view)
    const shortcut = panel().querySelector<HTMLButtonElement>('button[aria-label="自定义信息条"]')
    expect(shortcut).not.toBeNull()
    await act(async () => {
      shortcut!.click()
      await import('./ListColumnCustomizerInner')
    })
    expect(dialog()).not.toBeNull()

    await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(host.textContent).toContain(first.symbol)
    await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(dialog()).toBeNull()
    expect(button(view).getAttribute('aria-selected')).toBe('true')
  }
})

it('从齿轮添加和隐藏扩展字段，保存失败可重试并保留旧默认方案与日 K 首屏', async () => {
  const { api } = await import('@/lib/api')
  const old: ColumnConfig = {
    id: 'ext:sector:industry', label: '行业', visible: true,
    source: { type: 'ext', configId: 'sector', fieldName: 'industry' },
  }
  const layout = { fields: [old], baseline: [old] }
  client.setQueryData(QK.preferences, { stock_info_bar_layout: layout })
  vi.spyOn(api, 'preferences').mockImplementation(async () => client.getQueryData<Preferences>(QK.preferences)!)
  const schema = { items: [{
    id: 'sector', label: '行业与题材', mode: 'snapshot',
    columns: [
      { name: 'industry', label: '行业', type: 'TEXT' },
      { name: 'theme', label: '题材', type: 'TEXT' },
    ],
  }] }
  client.setQueryData(QK.extDataSchemaAll, schema)
  vi.spyOn(api, 'extDataSchemaAll').mockResolvedValue(schema)
  const save = vi.spyOn(api, 'updateStockInfoBarLayout')
    .mockRejectedValueOnce(new Error('保存失败，请重试'))
    .mockImplementation(async next => ({ stock_info_bar_layout: next }))

  await setup()
  const dialog = () => host.querySelector('[role="dialog"][aria-label="信息条指标"]')
  const row = (id: string) => dialog()?.querySelector<HTMLElement>('[data-col-row="' + id + '"]')
  const openCustomizer = async () => {
    click('默认配置')
    await act(async () => button('自定义信息条').click())
    await vi.waitFor(async () => {
      await act(async () => {})
      expect(dialog()).not.toBeNull()
    })
  }
  await openCustomizer()
  expect(row(old.id)).not.toBeNull()
  act(() => row(old.id)!.querySelector<HTMLButtonElement>('button[title="移出列表"]')!.click())
  expect(row(old.id)).toBeNull()
  act(() => [...dialog()!.querySelectorAll('button')].find(el => el.textContent?.includes('行业与题材'))!.click())
  click('题材TEXT')
  expect(row('ext:sector:theme')).not.toBeNull()
  expect(save).not.toHaveBeenCalled()

  await act(async () => button('保存').click())
  await vi.waitFor(async () => {
    await act(async () => {})
    expect(dialog()?.querySelector('[role="alert"]')?.textContent).toBe('保存失败，请重试')
  })
  expect(row('ext:sector:theme')).not.toBeNull()
  expect(client.getQueryData<Preferences>(QK.preferences)?.stock_info_bar_layout).toEqual(layout)

  await act(async () => button('保存').click())
  await vi.waitFor(async () => {
    await act(async () => {})
    expect(dialog()).toBeNull()
  })
  const saved = client.getQueryData<Preferences>(QK.preferences)?.stock_info_bar_layout
  expect(saved?.fields).toEqual(expect.arrayContaining([
    { ...old, visible: false }, expect.objectContaining({ id: 'ext:sector:theme', visible: true }),
  ]))
  expect(saved?.baseline).toEqual([old])
  expect(panel().querySelector('[data-visible-bars]')?.getAttribute('data-visible-bars')).toBe('60')
  await openCustomizer()
  expect(row(old.id)).toBeNull()
  expect(row('ext:sector:theme')).not.toBeNull()
})

it('扩展按 order 和 id 追加，只有选中面板挂载，切股和重开遵循详情视图生命周期', async () => {
  const Research = vi.fn(({ symbol, name }: FrontendSlotContextMap['stock-preview.tabs']) =>
    <label>{symbol} {name ?? '无简称'}<input aria-label="草稿" /></label>)
  const Other = vi.fn(() => <div>其他面板</div>)
  const render = await setup([
    { name: 'stock-preview.tabs', id: 'daily', label: '研究', component: Research },
    { name: 'stock-preview.tabs', id: 'z', label: '附录', component: Other },
    { name: 'stock-preview.tabs', id: 'first', label: '概览', order: 1, component: Other },
    { name: 'stock-preview.footer', id: 'status', component: ({ view }) => <footer>{view}</footer> },
  ])
  expect(tabs()).toEqual([...chartTabs.slice(0, -1), '概览', '研究', '附录', '消息'])
  expect(Research).not.toHaveBeenCalled()
  expect(host.querySelector('footer')?.textContent).toBe('daily')
  click('研究')
  expect(panel().getAttribute('aria-labelledby')).toBe(button('研究').id)
  expect(panel().textContent).toBe('600000.SH 浦发银行')
  expect(host.querySelector('footer, [aria-label="分时周期"], [title="刷新"]')).toBeNull()
  expect(host.textContent).not.toContain('半年')
  panel().querySelector('input')!.value = '仅限第一只股票'
  await act(async () => {
    button('研究').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
  })
  expect(button('研究').getAttribute('aria-selected')).toBe('true')
  expect(panel().textContent).toBe('000001.SZ 无简称')
  expect(panel().querySelector('input')!.value).toBe('')
  expect(Other).not.toHaveBeenCalled()
  click('周 K')
  expect(panel().textContent).toContain('日线 000001.SZ')
  expect(host.querySelector('footer')?.textContent).toBe('daily')
  click('日 K')
  expect(panel().textContent).toContain('日线 000001.SZ')
  click('附录')
  expect(panel().textContent).toBe('其他面板')
  await render({ symbol: null })
  await render(first)
  expect(button('日 K').getAttribute('aria-selected')).toBe('true')
})

it('日 K 和周 K 直接提供自定义指标，并可切换到扩展标签', async () => {
  const render = await setup([{ name: 'stock-preview.tabs', id: 'research', label: '研究', component: () => <span>扩展面板</span> }])
  const modeSwitch = () => [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '自定义指标')
  expect(modeSwitch()).toBeUndefined()
  expect(panel().querySelector('[data-custom-indicators="true"]')).not.toBeNull()
  click('研究')
  expect(panel().textContent).toBe('扩展面板')
  click('周 K')
  expect(modeSwitch()).toBeUndefined()
  expect(panel().querySelector('[data-custom-indicators="true"]')).not.toBeNull()
  await render(second)
  expect(panel().querySelector('[data-custom-indicators="true"]')).not.toBeNull()
  await render({ symbol: null })
  await render(first)
  expect(button('日 K').getAttribute('aria-selected')).toBe('true')
  expect(panel().querySelector('[data-custom-indicators="true"]')).not.toBeNull()
})

it('单个懒加载扩展的加载和渲染失败局限于面板，仍能切回内置图表', async () => {
  let fail!: (error: Error) => void
  const load = vi.fn(() => new Promise<{ default: () => null }>((_, reject) => { fail = reject }))
  await setup([{ name: 'stock-preview.tabs', id: 'broken', label: '研究', component: lazy(load) }])
  expect(load).not.toHaveBeenCalled()
  click('研究')
  expect(panel().querySelector('[role=status]')).not.toBeNull()
  const log = vi.spyOn(console, 'error').mockImplementation(() => {})
  await act(async () => fail(new Error('测试加载失败')))
  expect(panel().textContent).toContain('扩展 example 暂时不可用')
  expect(log).toHaveBeenCalled()
  click('周 K')
  expect(panel().textContent).toContain('日线 600000.SH')
})
