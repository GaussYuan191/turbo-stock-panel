import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity, Loader2, Lock, RefreshCw } from 'lucide-react'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { api, type IndexInstrument, type IndexQuote, type KlineRow, type MinuteKlineRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useCapabilityMatrix } from '@/lib/useSharedQueries'
import type { OHLC } from '@/lib/chart-types'
import { PageHeader } from '@/components/PageHeader'
import { DatePicker } from '@/components/DatePicker'
import { LightweightDaily } from '@/components/charts/LightweightDaily'
import { LightweightIntraday } from '@/components/charts/LightweightIntraday'
import { KlinePeriodControls } from '@/components/charts/KlinePeriodControls'
import { PeriodicKlineChart } from '@/components/charts/PeriodicKlineChart'
import { cnToday } from '@/lib/kline'
import type { KlinePeriod } from '@/lib/kline-periods'

function defaultRange() {
  const now = new Date()
  const end = now.toISOString().slice(0, 10)
  const s = new Date(now)
  s.setMonth(s.getMonth() - 6)
  return { start: s.toISOString().slice(0, 10), end }
}

function toOHLC(rows: KlineRow[]): OHLC[] {
  return rows
    .filter(r => r?.date != null && r.open != null && r.close != null)
    .map(r => ({
      date: typeof r.date === 'string' ? r.date.slice(0, 10) : String(r.date),
      open: Number(r.open),
      high: Number(r.high),
      low: Number(r.low),
      close: Number(r.close),
      volume: Number(r.volume ?? 0),
      ma5: r.ma5 != null ? Number(r.ma5) : null,
      ma10: r.ma10 != null ? Number(r.ma10) : null,
      ma20: r.ma20 != null ? Number(r.ma20) : null,
      ma60: r.ma60 != null ? Number(r.ma60) : null,
      macd_dif: r.macd_dif != null ? Number(r.macd_dif) : null,
      macd_dea: r.macd_dea != null ? Number(r.macd_dea) : null,
      macd_hist: r.macd_hist != null ? Number(r.macd_hist) : null,
      rsi_6: r.rsi_6 != null ? Number(r.rsi_6) : null,
      rsi_14: r.rsi_14 != null ? Number(r.rsi_14) : null,
      rsi_24: r.rsi_24 != null ? Number(r.rsi_24) : null,
      kdj_k: r.kdj_k != null ? Number(r.kdj_k) : null,
      kdj_d: r.kdj_d != null ? Number(r.kdj_d) : null,
      kdj_j: r.kdj_j != null ? Number(r.kdj_j) : null,
      boll_upper: r.boll_upper != null ? Number(r.boll_upper) : null,
      boll_lower: r.boll_lower != null ? Number(r.boll_lower) : null,
    }))
}

function fmtPct(v: number | null | undefined) {
  if (v == null || Number.isNaN(Number(v))) return '--'
  return `${Number(v).toFixed(2)}%`
}

function fmtNum(v: number | null | undefined, digits = 2) {
  if (v == null || Number.isNaN(Number(v))) return '--'
  return Number(v).toFixed(digits)
}

export function Indices() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const symbolParam = searchParams.get('symbol') ?? ''
  const [selected, setSelected] = useState<string>(symbolParam)
  const [range, setRange] = useState(defaultRange)
  const [period, setPeriod] = useState<KlinePeriod>('daily')
  const [periodEnd, setPeriodEnd] = useState<string>()
  const [selectedDate, setSelectedDate] = useState<string | null>(null)
  const [linkedPrice, setLinkedPrice] = useState<number | null>(null)

  const matrix = useCapabilityMatrix()
  const hasMinuteCap = matrix.data?.capabilities.some(cap => cap.id === 'minute' && cap.usable) ?? false

  const catalog = useQuery({ queryKey: QK.indexCatalog, queryFn: api.indexCatalog, staleTime: Infinity })
  const topRows = catalog.data?.rows ?? []
  const symbols = topRows.map(item => item.symbol)

  const selectedSymbol = selected || topRows[0]?.symbol || ''

  useEffect(() => {
    if (symbolParam && symbolParam !== selected) setSelected(symbolParam)
  }, [selected, symbolParam])

  const selectIndex = (symbol: string) => {
    setSelected(symbol)
    setSearchParams({ symbol })
  }

  const quotes = useQuery({
    queryKey: QK.indexQuotesFor(symbols),
    queryFn: () => api.indexQuotes(symbols),
    enabled: symbols.length > 0,
    placeholderData: (prev) => prev,
  })

  const daily = useQuery({
    queryKey: QK.indexDaily(selectedSymbol, range.start, range.end),
    queryFn: () => api.indexDaily(selectedSymbol, 180, range),
    enabled: !!selectedSymbol,
    placeholderData: (prev) => prev,
  })

  const minute = useQuery({
    queryKey: QK.indexMinute(selectedSymbol, selectedDate ?? ''),
    queryFn: () => api.indexMinute(selectedSymbol, selectedDate ?? undefined),
    enabled: period === 'daily' && !!selectedSymbol && !!selectedDate && hasMinuteCap,
  })

  const syncDaily = useMutation({
    mutationFn: () => api.syncIndexDaily(365),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.indexQuotes })
      qc.invalidateQueries({ queryKey: ['index-daily'] })
    },
  })

  const quoteBySymbol = useMemo(() => {
    const m = new Map<string, IndexQuote>()
    for (const q of quotes.data?.rows ?? []) m.set(q.symbol, q)
    return m
  }, [quotes.data?.rows])
  const selectedQuote = selectedSymbol ? quoteBySymbol.get(selectedSymbol) : null
  const selectedQuoteValue = selectedQuote?.last_price ?? selectedQuote?.price ?? selectedQuote?.close
  const selectedQuotePct = selectedQuote?.change_pct ?? selectedQuote?.pct

  const chartRows = useMemo(() => toOHLC(daily.data?.symbol === selectedSymbol ? daily.data.rows : []), [daily.data, selectedSymbol])
  const selectedInfo = topRows.find(r => r.symbol === selectedSymbol) || daily.data?.index_info
  const minuteRows: MinuteKlineRow[] = minute.data?.symbol === selectedSymbol
    && minute.data?.date === selectedDate && daily.data?.symbol === selectedSymbol
    ? minute.data.rows : []
  const selectedIdx = selectedDate ? chartRows.findIndex(r => r.date === selectedDate) : -1
  const prevClose = selectedIdx > 0
    ? chartRows[selectedIdx - 1].close
    : chartRows.length >= 2
      ? chartRows[chartRows.length - 2].close
      : undefined

  useEffect(() => {
    setSelectedDate(null)
    setLinkedPrice(null)
  }, [selectedSymbol])

  useEffect(() => {
    if ((!selectedDate || !chartRows.some(r => r.date === selectedDate)) && chartRows.length > 0 && daily.data?.symbol === selectedSymbol) {
      setSelectedDate(chartRows[chartRows.length - 1].date)
    }
  }, [chartRows, daily.data?.symbol, selectedDate, selectedSymbol])
  const renderIndexItem = (item: IndexInstrument) => {
    const q = quoteBySymbol.get(item.symbol)
    const pct = q?.change_pct ?? q?.pct
    const current = q?.last_price ?? q?.price ?? q?.close
    const active = item.symbol === selectedSymbol
    return (
      <button
        key={item.symbol}
        onClick={() => selectIndex(item.symbol)}
        className={`w-full rounded-btn px-2 py-2 text-left transition-colors ${active ? 'bg-accent/15 text-foreground' : 'hover:bg-elevated text-secondary'}`}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-xs font-medium">{item.name || item.symbol}</span>
          <span className={`text-[10px] font-mono ${Number(pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>{fmtPct(pct)}</span>
        </div>
        <div className="mt-0.5 flex items-center justify-between text-[10px] font-mono text-muted">
          <span>{item.symbol}</span>
          <span>{fmtNum(current)}</span>
        </div>
      </button>
    )
  }

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col bg-base">
      <PageHeader
        title="指数"
        subtitle="主要指数行情 · K 线与分时"
        className="shrink-0 max-md:pl-16"
        right={
          <button
            type="button"
            onClick={() => syncDaily.mutate()}
            disabled={syncDaily.isPending}
            aria-busy={syncDaily.isPending}
            className="inline-flex min-h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn bg-accent px-2.5 text-xs font-medium text-white transition-colors hover:bg-accent/90 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-50 [@media(pointer:coarse)]:min-h-9"
          >
            {syncDaily.isPending ? <Loader2 aria-hidden="true" className="size-3.5 animate-spin" /> : <RefreshCw aria-hidden="true" className="size-3.5" />}
            同步指数日K
          </button>
        }
      />

      <div className="grid min-h-0 flex-1 grid-cols-1 content-start gap-3 overflow-auto p-3 md:px-5 lg:grid-cols-[15rem_minmax(0,1fr)]">
        <aside className="rounded-card border border-border bg-surface p-3">
          <div className="mb-2 px-1 text-[11px] uppercase tracking-wider text-muted">主要指数</div>
          {catalog.isPending && <div className="px-1 text-xs text-muted">正在读取指数列表…</div>}
          {catalog.isError && <button type="button" onClick={() => void catalog.refetch()} className="px-1 text-xs text-accent">重新获取指数列表</button>}
          <div className="grid grid-cols-2 gap-1 lg:block lg:space-y-1">
            {topRows.map(renderIndexItem)}
          </div>
        </aside>

        <section aria-label="指数行情" className="min-w-0 rounded-card border border-border bg-surface p-3">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Activity className="h-4 w-4 text-accent" />
                <h2 className="truncate text-sm font-semibold text-foreground">
                  {selectedInfo?.name || selectedSymbol || '未选择指数'}
                </h2>
                {selectedSymbol && <span className="font-mono text-xs text-muted">{selectedSymbol}</span>}
                {selectedSymbol && <span className="font-mono text-xs text-foreground">{fmtNum(selectedQuoteValue)}</span>}
                {selectedSymbol && <span className={`font-mono text-xs ${Number(selectedQuotePct ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>{fmtPct(selectedQuotePct)}</span>}
              </div>
              <div className="mt-1 text-xs text-muted">
                主要指数行情 {topRows.filter(row => quoteBySymbol.get(row.symbol)?.last_price != null).length} 只 · 日K来源 {daily.data?.source ?? '--'}
              </div>
            </div>
            {period === 'daily' ? <div className="flex min-w-0 items-center gap-2 text-xs">
              <DatePicker
                ariaLabel="日K开始日期"
                value={range.start}
                max={range.end || cnToday()}
                onChange={start => setRange(r => ({ ...r, start }))}
                buttonClassName="h-7 bg-base text-secondary"
              />
              <span className="text-muted">至</span>
              <DatePicker
                ariaLabel="日K结束日期"
                value={range.end}
                min={range.start || undefined}
                max={cnToday()}
                onChange={end => setRange(r => ({ ...r, end }))}
                buttonClassName="h-7 bg-base text-secondary"
              />
            </div> : <div className="flex min-w-0 items-center gap-2 text-xs text-muted">
              <span>截止日期</span>
              <DatePicker
                ariaLabel="截止日期"
                value={periodEnd ?? range.end}
                max={cnToday()}
                onChange={value => setPeriodEnd(value || undefined)}
                buttonClassName="h-7 bg-base text-secondary"
              />
            </div>}
          </div>

          <div className="mb-2"><KlinePeriodControls value={period} onChange={setPeriod} /></div>
          {period !== 'daily' ? (
            <PeriodicKlineChart symbol={selectedSymbol} period={period} end={periodEnd ?? range.end} height={620} />
          ) : <>
          {daily.isLoading && <div className="py-10 text-center text-sm text-muted">日K加载中…</div>}
          {daily.isError && (
            <div className="py-4">
              <DataRecoveryHint
                compact
                message="指数日K加载失败"
                actions={[
                  { label: '同步指数日 K', onClick: () => syncDaily.mutate(), disabled: syncDaily.isPending, primary: true },
                  { label: '指数日 K 设置', to: '/data?open=index' },
                ]}
              />
            </div>
          )}
          {!daily.isLoading && !daily.isError && chartRows.length === 0 && (
            <div className="rounded-card bg-elevated p-6">
              <DataRecoveryHint
                message="暂无日K数据。可以先同步指数日K，或选择其他指数。"
                actions={[
                  { label: syncDaily.isPending ? '同步中…' : '同步指数日 K', onClick: () => syncDaily.mutate(), disabled: syncDaily.isPending, primary: true },
                  { label: '指数日 K 设置', to: '/data?open=index' },
                ]}
              />
            </div>
          )}
          {chartRows.length > 0 && (
            <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
              <div className="min-w-0 flex-1">
                <LightweightDaily
                  data={chartRows}
                  height={620}
                  showMA={true}
                  showInfoBar={true}
                  symbol={selectedSymbol}
                  linkedPrice={linkedPrice}
                  onDateClick={(date) => {
                    setSelectedDate(date)
                    setLinkedPrice(null)
                  }}
                  visibleBars={48}
                  activeIndicators={['vol', 'macd']}
                />
              </div>
              <div className="min-w-0 lg:flex-1 lg:border-l lg:border-border lg:pl-3" style={{ height: 620 }}>
                {!hasMinuteCap ? (
                  <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
                    <Lock className="h-5 w-5 text-muted" />
                    <div className="text-xs text-secondary">指数分时数据不可用</div>
                    <div className="text-[10px] text-muted">请在数据源设置中选择可用的分钟 K 来源</div>
                    <Link
                      to="/settings?tab=data-sources"
                      className="mt-1 inline-flex items-center rounded-btn border border-border bg-surface px-2.5 py-1 text-xs font-medium text-accent hover:border-accent/40"
                    >
                      前往数据源配置
                    </Link>
                  </div>
                ) : (
                  <>
                    {minute.isLoading && <div className="py-2 text-xs text-muted">分时加载中…</div>}
                    {minute.isError && (
                      <div className="flex h-full items-center justify-center px-4">
                        <DataRecoveryHint
                          compact
                          message="分时数据加载失败"
                          actions={[
                            { label: '重新获取', onClick: () => void minute.refetch(), primary: true },
                            { label: '分钟 K 管理', to: '/data?open=minute' },
                          ]}
                        />
                      </div>
                    )}
                    {!minute.isLoading && !minute.isError && minuteRows.length === 0 && (
                      <div className="flex h-full items-center justify-center px-4">
                        <DataRecoveryHint
                          compact
                          message="暂无分时数据"
                          actions={[
                            { label: '重新获取', onClick: () => void minute.refetch(), primary: true },
                            { label: '分钟 K 管理', to: '/data?open=minute' },
                          ]}
                        />
                      </div>
                    )}
                    {minuteRows.length > 0 && (
                      <LightweightIntraday
                        key={`${selectedSymbol}:${selectedDate}`}
                        symbol={selectedSymbol}
                        assetType="index"
                        data={minuteRows}
                        intervalMinutes={minute.data?.frequency === '5m' ? 5 : 1}
                        height={620}
                        prevClose={prevClose}
                        date={selectedDate ?? undefined}
                        showLimitLines={false}
                        showAvgLine={false}
                        onPriceHover={setLinkedPrice}
                      />
                    )}
                  </>
                )}
              </div>
            </div>
          )}
          </>}
        </section>
      </div>
    </div>
  )
}
