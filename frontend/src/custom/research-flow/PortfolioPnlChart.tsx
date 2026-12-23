import { useEffect, useMemo, useRef, useState } from 'react'
import * as echarts from 'echarts'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import type { PortfolioPnlHistory, PortfolioPnlPoint } from '@/lib/api'
import { fmtPct, priceColorClass } from '@/lib/format'
import { useChartTheme } from '@/lib/theme'
import { portfolioAmount } from './portfolioValuation'
import { SortableTable } from '@/components/SortableTable'

export const ACCOUNT_COLOR_MAP: Record<string, { hex: string; dot: string; badge: string }> = {
  blue: { hex: '#3b82f6', dot: 'bg-blue-500', badge: 'border-blue-500/40 bg-blue-500/10 text-blue-700 dark:text-blue-400' },
  emerald: { hex: '#10b981', dot: 'bg-emerald-500', badge: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400' },
  amber: { hex: '#f59e0b', dot: 'bg-amber-500', badge: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400' },
  violet: { hex: '#8b5cf6', dot: 'bg-violet-500', badge: 'border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-400' },
  rose: { hex: '#f43f5e', dot: 'bg-rose-500', badge: 'border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-400' },
  cyan: { hex: '#06b6d4', dot: 'bg-cyan-500', badge: 'border-cyan-500/40 bg-cyan-500/10 text-cyan-700 dark:text-cyan-400' },
}

export function resolveAccountColor(color?: string | null) {
  return ACCOUNT_COLOR_MAP[color ?? ''] ?? ACCOUNT_COLOR_MAP.blue
}

const DAY_OPTIONS = [15, 30, 60, 120] as const

export function PortfolioPnlChart({
  history,
  selectedAccount,
  days,
  onDaysChange,
  isFetching,
}: {
  history?: PortfolioPnlHistory
  selectedAccount: string
  days: number
  onDaysChange: (days: number) => void
  isFetching: boolean
}) {
  const ct = useChartTheme()
  const [metric, setMetric] = useState<'cumulative' | 'daily'>('cumulative')
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const hostRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)

  const dates = history?.dates ?? []
  const activeAccounts = useMemo(() => {
    const accounts = history?.accounts ?? []
    if (selectedAccount !== '__ALL__') {
      return accounts.filter(acc => acc.account === selectedAccount)
    }
    const withLots = accounts.filter(acc => acc.lot_count > 0 || acc.series.some(pt => pt.floating_pnl != null))
    return withLots.length > 0 ? withLots : accounts.slice(0, 1)
  }, [history?.accounts, selectedAccount])

  const option = useMemo<echarts.EChartsOption | null>(() => {
    if (!history || !dates.length) return null
    const multiAll = selectedAccount === '__ALL__' && activeAccounts.length > 1

    const series: echarts.SeriesOption[] = []
    if (metric === 'cumulative') {
      if (multiAll) {
        series.push({
          name: '全部合计',
          type: 'line',
          smooth: false,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { width: 2.5, type: 'dashed', color: ct.textStrong },
          itemStyle: { color: ct.textStrong },
          data: history.total.map(pt => pt.floating_pnl),
        })
      }
      for (const acc of activeAccounts) {
        const hex = resolveAccountColor(acc.color).hex
        series.push({
          name: acc.account,
          type: 'line',
          smooth: false,
          symbol: 'circle',
          symbolSize: 5,
          lineStyle: { width: 2, color: hex },
          itemStyle: { color: hex },
          areaStyle: !multiAll ? { color: hex, opacity: 0.12 } : undefined,
          data: acc.series.map(pt => pt.floating_pnl),
        })
      }
    } else if (multiAll) {
      for (const acc of activeAccounts) {
        const hex = resolveAccountColor(acc.color).hex
        series.push({
          name: acc.account,
          type: 'bar',
          stack: 'daily',
          barMaxWidth: 22,
          itemStyle: { color: hex },
          data: acc.series.map(pt => pt.daily_pnl_change),
        })
      }
      series.push({
        name: '全部合计',
        type: 'line',
        smooth: false,
        symbol: 'circle',
        symbolSize: 4,
        lineStyle: { width: 1.5, type: 'dashed', color: ct.textStrong },
        itemStyle: { color: ct.textStrong },
        data: history.total.map(pt => pt.daily_pnl_change),
      })
    } else {
      const targetSeries: PortfolioPnlPoint[] =
        selectedAccount === '__ALL__' ? history.total : (activeAccounts[0]?.series ?? [])
      const targetName = selectedAccount === '__ALL__' ? '全部账户日变动' : (activeAccounts[0]?.account ?? selectedAccount)
      series.push({
        name: targetName,
        type: 'bar',
        barMaxWidth: 26,
        data: targetSeries.map(pt => {
          const val = pt.daily_pnl_change
          return {
            value: val,
            itemStyle: {
              color: val == null ? ct.text : val >= 0 ? ct.bull : ct.bear,
            },
          }
        }),
      })
    }

    return {
      animation: false,
      grid: { top: 34, right: 18, bottom: 26, left: 68 },
      legend: {
        top: 0,
        right: 8,
        textStyle: { color: ct.text, fontSize: 11 },
      },
      tooltip: {
        trigger: 'axis',
        backgroundColor: ct.tooltipBg,
        borderColor: ct.tooltipBorder,
        textStyle: { color: ct.tooltipText, fontSize: 12 },
        formatter: (raw: unknown) => {
          const list = Array.isArray(raw) ? raw : [raw]
          const first = list[0] as { axisValue?: string } | undefined
          const day = first?.axisValue ?? ''
          const dayIdx = dates.indexOf(day)
          const rowsHtml = list
            .map(entry => {
              const item = entry as { seriesName?: string; marker?: string }
              const sName = item.seriesName ?? ''
              const pt =
                sName === '全部合计' || sName === '全部账户日变动'
                  ? history.total[dayIdx]
                  : history.accounts.find(a => a.account === sName)?.series[dayIdx]
              if (!pt || pt.floating_pnl == null) {
                return `<div>${item.marker ?? ''}${sName}: <span style="color:${ct.text}">—</span></div>`
              }
              const ret = pt.return_pct != null ? ` (${fmtPct(pt.return_pct)})` : ''
              const dChange = pt.daily_pnl_change != null ? `${portfolioAmount(pt.daily_pnl_change)} 元` : '—'
              return `<div style="display:flex;justify-content:space-between;gap:16px"><span>${item.marker ?? ''}${sName}</span><span style="font-family:monospace">浮盈 ${portfolioAmount(pt.floating_pnl)}${ret} · 日变 ${dChange}</span></div>`
            })
            .join('')
          return `<div style="font-weight:600;margin-bottom:4px">${day}</div>${rowsHtml}`
        },
      },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: ct.border } },
        axisLabel: { color: ct.text, fontSize: 11, formatter: (v: string) => v.slice(5) },
      },
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: ct.grid } },
        axisLabel: {
          color: ct.text,
          fontSize: 11,
          formatter: (v: number) => (Math.abs(v) >= 10_000 ? `${(v / 10_000).toFixed(1)}万` : String(Math.round(v))),
        },
      },
      series,
    }
  }, [history, dates, selectedAccount, activeAccounts, metric, ct])

  useEffect(() => {
    if (view !== 'chart' || !hostRef.current) return
    const instance = echarts.init(hostRef.current)
    chartRef.current = instance
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(hostRef.current)
    return () => {
      observer.disconnect()
      instance.dispose()
      chartRef.current = null
    }
  }, [view, option != null])

  useEffect(() => {
    if (view !== 'chart' || !option) return
    chartRef.current?.setOption(option, { notMerge: true })
  }, [view, option])

  const reverseRows = useMemo(() => {
    if (!history) return []
    return dates
      .map((dateStr, idx) => ({
        date: dateStr,
        idx,
        total: history.total[idx],
      }))
      .reverse()
  }, [history, dates])

  return (
    <div className="mb-4 rounded-card border border-border bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[15px] font-semibold text-foreground">
            分账户每日持仓浮盈变化
            {selectedAccount !== '__ALL__' && (
              <span className="ml-2 text-xs font-normal text-accent">· {selectedAccount}</span>
            )}
          </h2>
          <p className="text-xs text-muted">
            {history?.as_of ? `截至 ${history.as_of}` : '基于本地日线与最新报价估算'} ·{' '}
            {history?.price_basis === 'close_fallback' ? '部分标的回退复权收盘价' : '未复权收盘价口径'}
            {isFetching ? ' · 更新中…' : ''}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="inline-flex rounded-btn border border-border bg-base p-0.5">
            {DAY_OPTIONS.map(opt => (
              <button
                key={opt}
                type="button"
                aria-pressed={days === opt}
                onClick={() => onDaysChange(opt)}
                className={`rounded px-2 py-1 ${days === opt ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
              >
                {opt}日
              </button>
            ))}
          </div>

          <div className="inline-flex rounded-btn border border-border bg-base p-0.5">
            <button
              type="button"
              aria-pressed={metric === 'cumulative'}
              onClick={() => setMetric('cumulative')}
              className={`rounded px-2.5 py-1 ${metric === 'cumulative' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
            >
              累计浮盈曲线
            </button>
            <button
              type="button"
              aria-pressed={metric === 'daily'}
              onClick={() => setMetric('daily')}
              className={`rounded px-2.5 py-1 ${metric === 'daily' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
            >
              每日浮盈变动
            </button>
          </div>

          <div className="inline-flex rounded-btn border border-border bg-base p-0.5">
            <button
              type="button"
              aria-pressed={view === 'chart'}
              onClick={() => setView('chart')}
              className={`rounded px-2.5 py-1 ${view === 'chart' ? 'bg-elevated text-foreground' : 'text-secondary hover:text-foreground'}`}
            >
              图表
            </button>
            <button
              type="button"
              aria-pressed={view === 'table'}
              onClick={() => setView('table')}
              className={`rounded px-2.5 py-1 ${view === 'table' ? 'bg-elevated text-foreground' : 'text-secondary hover:text-foreground'}`}
            >
              每日明细
            </button>
          </div>
        </div>
      </div>

      {!dates.length && (
        <div key="pnl-empty" className="flex min-h-52 items-center justify-center rounded border border-dashed border-border p-4">
          <DataRecoveryHint
            compact
            message="暂无有效数量的持仓历史日线数据（登记数量与成本价大于 0 后即可追踪每日浮盈变化）。"
            actions={[
              { label: '管理持仓批次', to: '/lots' },
              { label: '前往同步日 K', to: '/data?open=daily' },
            ]}
          />
        </div>
      )}
      {dates.length > 0 && view === 'chart' && (
        <div key="pnl-chart">
          <div ref={hostRef} role="img" aria-label="分账户每日持仓浮盈变化图表" className="h-64 w-full" />
        </div>
      )}
      {dates.length > 0 && view === 'table' && (
        <div key="pnl-table" className="max-h-72 overflow-auto rounded border border-border/70 table-scroll">
          <SortableTable className="w-full min-w-[680px] text-left text-xs">
            <thead className="sticky top-0 border-b border-border bg-elevated text-secondary">
              <tr>
                <th className="px-3 py-2 font-medium">交易日</th>
                {selectedAccount === '__ALL__' ? (
                  <>
                    <th className="px-3 py-2 font-medium">合计浮盈（元）</th>
                    <th className="px-3 py-2 font-medium">合计日变动</th>
                    <th className="px-3 py-2 font-medium">合计收益率</th>
                    {activeAccounts.map(acc => (
                      <th key={acc.account} className="px-3 py-2 font-medium">
                        <span className="inline-flex items-center gap-1.5">
                          <span className={`h-2 w-2 rounded-full ${resolveAccountColor(acc.color).dot}`} />
                          {acc.account}
                        </span>
                      </th>
                    ))}
                  </>
                ) : (
                  <>
                    <th className="px-3 py-2 font-medium">当日累计浮盈（元）</th>
                    <th className="px-3 py-2 font-medium">当日浮盈变动（元）</th>
                    <th className="px-3 py-2 font-medium">收益率</th>
                    <th className="px-3 py-2 font-medium">估算市值（元）</th>
                    <th className="px-3 py-2 font-medium">持仓成本（元）</th>
                  </>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60 font-mono tabular-nums">
              {reverseRows.map(({ date: d, idx, total }) => {
                if (selectedAccount !== '__ALL__') {
                  const pt = activeAccounts[0]?.series[idx]
                  return (
                    <tr key={d} className="hover:bg-elevated/35">
                      <td className="px-3 py-2 text-secondary">{d}</td>
                      <td className={`px-3 py-2 ${priceColorClass(pt?.floating_pnl)}`}>{portfolioAmount(pt?.floating_pnl ?? null)}</td>
                      <td className={`px-3 py-2 ${priceColorClass(pt?.daily_pnl_change)}`}>{portfolioAmount(pt?.daily_pnl_change ?? null)}</td>
                      <td className={`px-3 py-2 ${priceColorClass(pt?.return_pct)}`}>{fmtPct(pt?.return_pct)}</td>
                      <td className="px-3 py-2 text-foreground">{portfolioAmount(pt?.market_value ?? null).replace(/^\+/, '')}</td>
                      <td className="px-3 py-2 text-secondary">{portfolioAmount(pt?.cost_value ?? null).replace(/^\+/, '')}</td>
                    </tr>
                  )
                }
                return (
                  <tr key={d} className="hover:bg-elevated/35">
                    <td className="px-3 py-2 text-secondary">{d}</td>
                    <td className={`px-3 py-2 ${priceColorClass(total?.floating_pnl)}`}>{portfolioAmount(total?.floating_pnl ?? null)}</td>
                    <td className={`px-3 py-2 ${priceColorClass(total?.daily_pnl_change)}`}>{portfolioAmount(total?.daily_pnl_change ?? null)}</td>
                    <td className={`px-3 py-2 ${priceColorClass(total?.return_pct)}`}>{fmtPct(total?.return_pct)}</td>
                    {activeAccounts.map(acc => {
                      const pt = acc.series[idx]
                      return (
                        <td key={acc.account} className="px-3 py-2">
                          <span className={priceColorClass(pt?.floating_pnl)}>{portfolioAmount(pt?.floating_pnl ?? null)}</span>
                          {pt?.daily_pnl_change != null && (
                            <span className={`ml-1.5 text-[11px] ${priceColorClass(pt.daily_pnl_change)}`}>
                              ({portfolioAmount(pt.daily_pnl_change)})
                            </span>
                          )}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          </SortableTable>
        </div>
      )}

      <p className="mt-2 text-[11px] text-muted">
        说明：按本地未复权日线（并衔接最新实时报价）逐日估算；已填写买入日期的批次自买入日起计入，新买入当日的变动按「收盘价 − 成本价」计算，未计佣金印花税及已清仓实现盈亏。
      </p>
    </div>
  )
}
