import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type ResearchDipCandidate } from '@/lib/api'
import { fmtBigNum, fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { SessionTools, inputClass, tableClass } from './SessionTools'
import { CopyPlanButton, QuickWatchlistButton, buildDipBuyPlan } from './trendActions'
import { SortableHeader, TrendKpiStrip, TrendNavigation, type SortDirection } from './trendWorkbench'

type PresetId = 'all' | 'top' | 'shrink' | 'bull_ma' | 'stabilize' | 'near_ma10' | 'near_ma20' | 'unwatched'
type DipSortKey = 'symbol' | 'setup_score' | 'recent_boards' | 'change' | 'distance' | 'vol_ratio_5d' | 'stop_buffer_ma30' | 'amount'

const PRESETS: { id: PresetId; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'top', label: '高分精选 ≥70' },
  { id: 'shrink', label: '缩量回踩 ≤0.85' },
  { id: 'bull_ma', label: '均线多头' },
  { id: 'stabilize', label: '企稳承接' },
  { id: 'near_ma10', label: '紧贴 MA10' },
  { id: 'near_ma20', label: '紧贴 MA20' },
  { id: 'unwatched', label: '仅未入池' },
]

function minMaDistance(item: ResearchDipCandidate): number {
  return Math.min(Math.abs(item.distance10), Math.abs(item.distance20))
}

function scoreToneClass(score?: number): string {
  if (score == null) return 'border-border bg-elevated/50 text-secondary'
  if (score >= 75) return 'border-bull/40 bg-bull/10 text-bull'
  if (score >= 55) return 'border-accent/40 bg-accent/10 text-accent'
  return 'border-border bg-elevated/50 text-secondary'
}

function tagToneClass(tag: string): string {
  if (tag.includes('警惕') || tag.includes('承压')) return 'border-bear/35 bg-bear/10 text-bear'
  if (tag.includes('缩量') || tag.includes('多头') || tag.includes('承接') || tag.includes('企稳')) {
    return 'border-bull/35 bg-bull/10 text-bull'
  }
  return 'border-accent/35 bg-accent/10 text-accent'
}

function PriceLadderBar({ item }: { item: ResearchDipCandidate }) {
  const high20 = item.high_20d && item.high_20d > item.close ? item.high_20d : Math.max(item.close * 1.05, item.ma10)
  const low = Math.min(item.ma30, item.ma20, item.close) * 0.99
  const span = Math.max(0.01, high20 - low)
  const pctPos = (price: number) => `${Math.max(2, Math.min(98, ((price - low) / span) * 100)).toFixed(1)}%`

  const markers = [
    { label: 'MA30止损', price: item.ma30, color: 'bg-bear text-bear' },
    { label: 'MA20', price: item.ma20, color: 'bg-warning text-warning' },
    { label: 'MA10', price: item.ma10, color: 'bg-accent text-accent' },
    { label: '现价', price: item.close, color: 'bg-foreground text-foreground' },
    { label: '前高20日', price: high20, color: 'bg-bull text-bull' },
  ]

  const risk = Math.max(0, item.close - item.ma30)
  const reward = Math.max(0, (item.high_20d ?? high20) - item.close)
  const rrRatio = risk > 0.005 ? reward / risk : null

  return (
    <div className="rounded-lg border border-border/80 bg-elevated/30 p-3">
      <div className="mb-2 flex items-center justify-between text-xs text-secondary">
        <span>攻防价位阶梯（前复权）</span>
        <span className="font-mono tabular-nums text-foreground">
          理论盈亏比 {rrRatio != null ? `${rrRatio.toFixed(2)} : 1` : '—'}
        </span>
      </div>
      <div className="relative my-5 h-2 rounded-full bg-elevated">
        <div
          className="absolute inset-y-0 rounded-full bg-accent/30"
          style={{
            left: pctPos(Math.min(item.ma30, item.close)),
            width: `${Math.max(4, Math.abs(((item.close - item.ma30) / span) * 100)).toFixed(1)}%`,
          }}
        />
        {markers.map(marker => (
          <div
            key={marker.label}
            className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2"
            style={{ left: pctPos(marker.price) }}
            title={`${marker.label}: ${fmtPrice(marker.price)}`}
          >
            <div className={`h-3.5 w-1.5 rounded-full ${marker.color.split(' ')[0]}`} />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
        <div className="rounded border border-border/60 bg-surface px-2.5 py-1.5">
          <div className="text-muted">低吸参考锚</div>
          <div className="mt-0.5 font-mono tabular-nums text-accent">
            {item.support_line === 'ma10' ? `MA10 · ${fmtPrice(item.ma10)}` : `MA20 · ${fmtPrice(item.ma20)}`}
          </div>
        </div>
        <div className="rounded border border-border/60 bg-surface px-2.5 py-1.5">
          <div className="text-muted">MA30 止损线</div>
          <div className="mt-0.5 font-mono tabular-nums text-bear">
            {fmtPrice(item.ma30)} ({item.stop_buffer_ma30 != null ? fmtPct(-Math.abs(item.stop_buffer_ma30)) : '—'})
          </div>
        </div>
        <div className="rounded border border-border/60 bg-surface px-2.5 py-1.5">
          <div className="text-muted">20日高点空间</div>
          <div className="mt-0.5 font-mono tabular-nums text-bull">
            {fmtPrice(item.high_20d)} ({item.pullback_from_high != null ? fmtPct(-item.pullback_from_high) : '—'})
          </div>
        </div>
      </div>
    </div>
  )
}

function DipBuyPlanCard({
  item,
  watched,
  onSelectTheme,
}: {
  item: ResearchDipCandidate
  watched: boolean
  onSelectTheme: (theme: string) => void
}) {
  const breakdown = item.score_breakdown
  const scoreItems = [
    { label: '量能萎缩', value: breakdown?.volume ?? 0, max: 25 },
    { label: '风报贴线', value: breakdown?.risk_reward ?? 0, max: 25 },
    { label: '均线结构', value: breakdown?.structure ?? 0, max: 20 },
    { label: 'K线承接', value: breakdown?.candle ?? 0, max: 15 },
    { label: '连板基因', value: breakdown?.pedigree ?? 0, max: 15 },
  ]
  const plan = buildDipBuyPlan(item)

  return (
    <aside className="rounded-card border border-border bg-surface p-4 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-[15px] font-semibold text-foreground">{item.name || item.symbol}</h2>
            <span className="font-mono text-xs text-muted">{item.symbol}</span>
            {item.industry && (
              <span className="rounded bg-elevated px-1.5 py-0.5 text-xs text-secondary">{item.industry}</span>
            )}
          </div>
          <p className="mt-1 text-xs text-secondary">
            近 30 日最高 <span className="font-mono text-foreground">{item.recent_boards} 板</span>
            {item.last_board_date ? `（末板 ${item.last_board_date}）` : ''} · 收盘{' '}
            <span className="font-mono text-foreground">{fmtPrice(item.close)}</span>{' '}
            <span className={`font-mono ${priceColorClass(item.change)}`}>{fmtPct(item.change)}</span>
          </p>
        </div>
        <div className={`rounded-lg border px-2.5 py-1 text-center ${scoreToneClass(item.setup_score)}`}>
          <div className="text-[11px] opacity-85">低吸质量分</div>
          <div className="font-mono text-lg font-semibold leading-tight tabular-nums">{item.setup_score ?? '—'}</div>
        </div>
      </div>

      {item.setup_tags && item.setup_tags.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {item.setup_tags.map(tag => (
            <span key={tag} className={`rounded border px-2 py-0.5 text-xs ${tagToneClass(tag)}`}>
              {tag}
            </span>
          ))}
        </div>
      )}

      <PriceLadderBar item={item} />

      {breakdown && (
        <div className="space-y-2">
          <div className="text-xs font-medium text-secondary">五维信号拆解</div>
          <div className="space-y-1.5">
            {scoreItems.map(part => (
              <div key={part.label} className="grid grid-cols-[64px_1fr_44px] items-center gap-2 text-xs">
                <span className="text-secondary">{part.label}</span>
                <div className="h-1.5 overflow-hidden rounded-full bg-elevated">
                  <div
                    className="h-full rounded-full bg-accent"
                    style={{ width: `${Math.min(100, Math.round((part.value / part.max) * 100))}%` }}
                  />
                </div>
                <span className="text-right font-mono tabular-nums text-foreground">
                  {part.value}/{part.max}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <dl className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-3">
        <div>
          <dt className="text-muted">5日量比（不含当日）</dt>
          <dd className="mt-0.5 font-mono tabular-nums text-foreground">
            {item.vol_ratio_5d != null ? `${item.vol_ratio_5d.toFixed(2)} 倍` : '—'}
          </dd>
        </div>
        <div>
          <dt className="text-muted">换手率 / 成交额</dt>
          <dd className="mt-0.5 font-mono tabular-nums text-foreground">
            {item.turnover_rate != null ? fmtPct(item.turnover_rate, 1) : '—'} / {fmtBigNum(item.amount)}
          </dd>
        </div>
        <div>
          <dt className="text-muted">下影承接比</dt>
          <dd className="mt-0.5 font-mono tabular-nums text-foreground">
            {item.lower_shadow_ratio != null ? `${(item.lower_shadow_ratio * 100).toFixed(0)}%` : '—'}
          </dd>
        </div>
      </dl>

      <div>
        <div className="mb-1.5 text-xs font-medium text-secondary">所属题材（点击筛选）</div>
        {item.themes && item.themes.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {item.themes.map(tag => (
              <button
                key={tag}
                type="button"
                onClick={() => onSelectTheme(tag)}
                className="rounded-btn border border-border bg-elevated/70 px-2 py-0.5 text-xs text-secondary hover:border-accent hover:text-accent"
              >
                {tag}
              </button>
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted">暂无题材标签</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
        <button
          type="button"
          onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined })}
          className="inline-flex h-8 items-center rounded-btn bg-accent px-3 text-xs font-medium text-white hover:opacity-90"
        >
          查看 K 线图
        </button>
        <QuickWatchlistButton
          symbol={item.symbol}
          name={item.name}
          watched={watched}
          note={`低吸雷达 ${item.recent_boards}板回踩`}
        />
        <CopyPlanButton plan={plan} showJournalLink />
      </div>
    </aside>
  )
}

export default function DipBuy() {
  const queryClient = useQueryClient()
  const [date, setDate] = useState('')
  const [minBoards, setMinBoards] = useState(2)
  const [tolerance, setTolerance] = useState(0.02)
  const [theme, setTheme] = useState('')
  const [industry, setIndustry] = useState('')
  const [search, setSearch] = useState('')
  const [preset, setPreset] = useState<PresetId>('all')
  const [sortKey, setSortKey] = useState<DipSortKey>('setup_score')
  const [sortDir, setSortDir] = useState<SortDirection>('desc')
  const [selectedSymbol, setSelectedSymbol] = useState('')

  const watchlist = useQuery({ queryKey: QK.watchlist, queryFn: api.watchlistList })
  const result = useQuery({
    queryKey: QK.researchDipBuy(date || undefined, minBoards, tolerance),
    queryFn: () => api.researchDipBuy(date || undefined, { minBoards, tolerance }),
    staleTime: 30_000,
  })
  const latest = queryClient.getQueryData<Awaited<ReturnType<typeof api.researchDipBuy>>>(
    QK.researchDipBuy(undefined, minBoards, tolerance),
  )
  const data = result.data
  const items = data?.items ?? []
  const dates = useMemo(
    () => [...new Set([...(data?.trading_dates ?? []), ...(latest?.trading_dates ?? [])])].sort(),
    [data?.trading_dates, latest?.trading_dates],
  )
  const watchedSymbols = useMemo(
    () => new Set((watchlist.data?.symbols ?? []).map(entry => entry.symbol)),
    [watchlist.data?.symbols],
  )

  const themes = useMemo(
    () => [...new Set(items.flatMap(item => item.themes ?? []))].sort((a, b) => a.localeCompare(b, 'zh')),
    [items],
  )
  const industries = useMemo(
    () => [...new Set(items.flatMap(item => (item.industry ? [item.industry] : [])))].sort((a, b) => a.localeCompare(b, 'zh')),
    [items],
  )

  const themeCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const item of items) {
      for (const t of item.themes ?? []) {
        counts.set(t, (counts.get(t) ?? 0) + 1)
      }
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh'))
  }, [items])

  const highQualityShrinkCount = useMemo(
    () =>
      items.filter(
        item =>
          (item.setup_score ?? 0) >= 70
          && item.vol_ratio_5d != null
          && item.vol_ratio_5d <= 0.85
          && Boolean(item.ma_bullish),
      ).length,
    [items],
  )

  const avgStopBuffer = useMemo(() => {
    const vals = items.map(item => item.stop_buffer_ma30).filter((v): v is number => v != null && Number.isFinite(v))
    if (!vals.length) return null
    return vals.reduce((acc, v) => acc + v, 0) / vals.length
  }, [items])

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase()
    const matchesPreset = (item: ResearchDipCandidate) => {
      if (preset === 'top') return (item.setup_score ?? 0) >= 70
      if (preset === 'shrink') return item.vol_ratio_5d != null && item.vol_ratio_5d <= 0.85
      if (preset === 'bull_ma') return Boolean(item.ma_bullish)
      if (preset === 'stabilize') return Boolean(item.is_bullish_candle) || (item.lower_shadow_ratio ?? 0) >= 0.3
      if (preset === 'near_ma10') return Math.abs(item.distance10) <= tolerance
      if (preset === 'near_ma20') return Math.abs(item.distance20) <= tolerance
      if (preset === 'unwatched') return !watchedSymbols.has(item.symbol)
      return true
    }

    const list = items.filter(
      item =>
        (!theme || (item.themes ?? []).includes(theme))
        && (!industry || item.industry === industry)
        && matchesPreset(item)
        && (!query
          || `${item.symbol} ${item.name ?? ''} ${item.industry ?? ''} ${(item.themes ?? []).join(' ')}`
            .toLowerCase()
            .includes(query)),
    )

    return [...list].sort((a, b) => {
      if (sortKey === 'symbol') {
        const sa = a.name || a.symbol
        const sb = b.name || b.symbol
        const cmp = sa.localeCompare(sb, 'zh-CN')
        return (sortDir === 'asc' ? cmp : -cmp) || a.symbol.localeCompare(b.symbol)
      }
      const getVal = (item: ResearchDipCandidate): number => {
        switch (sortKey) {
          case 'setup_score':
            return item.setup_score ?? -1
          case 'change':
            return item.change ?? -999
          case 'distance':
            return minMaDistance(item)
          case 'vol_ratio_5d':
            return item.vol_ratio_5d ?? 999
          case 'stop_buffer_ma30':
            return item.stop_buffer_ma30 ?? 999
          case 'recent_boards':
            return item.recent_boards
          case 'amount':
            return item.amount ?? -1
        }
      }
      const av = getVal(a)
      const bv = getVal(b)
      const diff = sortDir === 'asc' ? av - bv : bv - av
      return diff !== 0 ? diff : a.symbol.localeCompare(b.symbol)
    })
  }, [items, theme, industry, preset, search, sortKey, sortDir, tolerance, watchedSymbols])

  const selected = filtered.find(item => item.symbol === selectedSymbol) ?? filtered[0]
  const navList = filtered.map(({ symbol, name }) => ({ symbol, name }))

  function handleSort(key: string) {
    const typed = key as DipSortKey
    if (sortKey === typed) {
      setSortDir(dir => (dir === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(typed)
      setSortDir(typed === 'symbol' || typed === 'distance' || typed === 'vol_ratio_5d' || typed === 'stop_buffer_ma30' ? 'asc' : 'desc')
    }
  }

  const topTheme = themeCounts[0]

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="低吸雷达" subtitle="高标回踩 · 基于选定交易日前复权数据筛选多头企稳买点" />
      <TrendNavigation />
      <SessionTools
        date={date}
        onDate={value => { setDate(value); setTheme(''); setIndustry('') }}
        actual={data?.date}
        dates={dates}
        busy={result.isFetching}
        onRefresh={() => void result.refetch()}
      >
        <select
          aria-label="连板门槛"
          className={inputClass}
          value={minBoards}
          onChange={event => setMinBoards(Number(event.target.value))}
        >
          <option value={1}>连板 ≥ 1</option>
          <option value={2}>连板 ≥ 2（默认）</option>
          <option value={3}>连板 ≥ 3</option>
        </select>
        <select
          aria-label="贴线容差"
          className={inputClass}
          value={tolerance}
          onChange={event => setTolerance(Number(event.target.value))}
        >
          <option value={0.01}>贴线 ±1%</option>
          <option value={0.02}>贴线 ±2%（默认）</option>
          <option value={0.03}>贴线 ±3%</option>
          <option value={0.05}>贴线 ±5%</option>
        </select>
        {themes.length > 0 && (
          <select aria-label="题材筛选" className={inputClass} value={theme} onChange={event => setTheme(event.target.value)}>
            <option value="">全部题材</option>
            {themes.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        )}
        {industries.length > 0 && (
          <select aria-label="行业筛选" className={inputClass} value={industry} onChange={event => setIndustry(event.target.value)}>
            <option value="">全部行业</option>
            {industries.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        )}
        <input
          aria-label="搜索低吸标的"
          placeholder="搜索代码 / 名称 / 题材"
          value={search}
          onChange={event => setSearch(event.target.value)}
          className="h-9 w-44 rounded-input border border-border bg-surface px-3 text-sm"
        />
      </SessionTools>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
        {result.isPending && <p role="status" className="text-sm text-secondary">正在计算趋势回踩候选…</p>}
        {result.isError && <p role="alert" className="text-sm text-danger">低吸雷达读取失败，可刷新重试。</p>}
        {data && (
          <>
            <p className="mb-3 text-sm text-secondary">
              {data.date} · 近 30 日 ≥{minBoards} 板、收盘距 MA10/MA20 ≤ ±{(tolerance * 100).toFixed(0)}% 且守住 MA30、MA20 上行 · 共{' '}
              <span className="font-mono text-foreground">{items.length}</span> 只候选
            </p>
            {data.status !== 'ok' && (
              <DataRecoveryHint
                className="mb-3"
                message={data.status === 'missing' ? '所选日无已落盘的收盘数据。' : '前复权日线覆盖不足 31 个交易日。'}
                actions={[
                  { label: '前往同步日 K', to: '/data?open=daily', primary: true },
                  { label: '查看除权因子', to: '/data?open=adj_factor' },
                ]}
              />
            )}
            {data.status === 'ok' && (
              <>
                <TrendKpiStrip
                  items={[
                    {
                      label: '当前候选总数',
                      value: items.length,
                      hint: `筛出 ${filtered.length} 只 · 门槛 ≥${minBoards}板`,
                      onClick: () => { setPreset('all'); setTheme(''); setIndustry('') },
                      active: preset === 'all' && !theme && !industry,
                    },
                    {
                      label: '高分缩量多头',
                      value: highQualityShrinkCount,
                      hint: '质量分 ≥70 · 量比 ≤0.85 · 多头排列',
                      tone: highQualityShrinkCount > 0 ? 'bull' : 'default',
                      onClick: () => setPreset(current => (current === 'top' ? 'all' : 'top')),
                      active: preset === 'top',
                    },
                    {
                      label: '平均 MA30 止损缓冲',
                      value: avgStopBuffer != null ? fmtPct(avgStopBuffer, 2) : '—',
                      hint: '缓冲越小代表止损越紧、风报比越优',
                      tone: 'accent',
                    },
                    {
                      label: 'Top 聚集题材',
                      value: topTheme ? `${topTheme[0]} (${topTheme[1]})` : '—',
                      hint: topTheme ? '点击一键聚焦该题材候选' : '暂无题材分布',
                      onClick: topTheme ? () => setTheme(current => (current === topTheme[0] ? '' : topTheme[0])) : undefined,
                      active: Boolean(topTheme && theme === topTheme[0]),
                    },
                  ]}
                />

                <div className="mb-4 flex flex-wrap items-center gap-2">
                  {PRESETS.map(option => (
                    <button
                      key={option.id}
                      type="button"
                      aria-pressed={preset === option.id}
                      onClick={() => setPreset(option.id)}
                      className={`rounded-btn border px-2.5 py-1 text-xs transition-colors ${
                        preset === option.id
                          ? 'border-accent bg-accent/10 text-accent'
                          : 'border-border text-secondary hover:text-foreground'
                      }`}
                    >
                      {option.label}
                    </button>
                  ))}
                  {(theme || industry || search || preset !== 'all') && (
                    <button
                      type="button"
                      onClick={() => { setTheme(''); setIndustry(''); setSearch(''); setPreset('all') }}
                      className="rounded-btn border border-border px-2.5 py-1 text-xs text-muted hover:text-foreground"
                    >
                      重置筛选
                    </button>
                  )}
                </div>

                {!filtered.length ? (
                  <p className="text-sm text-secondary">
                    {items.length ? '当前筛选条件下暂无匹配的低吸标的。' : '当日没有满足趋势回踩条件的股票。'}
                  </p>
                ) : (
                  <div className="grid min-h-[28rem] flex-1 gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(340px,2fr)] xl:items-stretch">
                    <div className="relative flex min-h-[26rem] flex-col overflow-hidden rounded-card border border-border bg-surface xl:min-h-0">
                      <div className="table-scroll min-h-0 flex-1 !max-h-none xl:absolute xl:inset-0">
                      <table className={`${tableClass} min-w-[880px]`}>
                        <thead>
                          <tr>
                            <SortableHeader label="证券" sortKey="symbol" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="质量分" sortKey="setup_score" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="高标" sortKey="recent_boards" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="收盘 / 涨跌" sortKey="change" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="贴线均线" sortKey="distance" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="5日量比 / 成交" sortKey="vol_ratio_5d" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="止损缓冲" sortKey="stop_buffer_ma30" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <th className="whitespace-nowrap">操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {filtered.map(item => {
                            const isSelected = selected?.symbol === item.symbol
                            const isWatched = watchedSymbols.has(item.symbol)
                            const anchorLine = item.support_line === 'ma10' ? 'MA10' : 'MA20'
                            const anchorDist = item.support_line === 'ma10' ? item.distance10 : item.distance20
                            return (
                              <tr
                                key={item.symbol}
                                onClick={() => setSelectedSymbol(item.symbol)}
                                className={`cursor-pointer transition-colors ${isSelected ? 'bg-elevated/70' : 'hover:bg-elevated/35'}`}
                              >
                                <td className="min-w-[172px] whitespace-nowrap">
                                  <div className="flex items-center gap-1.5 whitespace-nowrap">
                                    <button
                                      type="button"
                                      className="whitespace-nowrap font-medium text-accent hover:underline"
                                      onClick={event => {
                                        event.stopPropagation()
                                        setSelectedSymbol(item.symbol)
                                      }}
                                    >
                                      {item.name || item.symbol}
                                    </button>
                                    {isWatched && (
                                      <span className="shrink-0 whitespace-nowrap rounded bg-accent/10 px-1 py-0.5 text-[10px] text-accent">自选</span>
                                    )}
                                  </div>
                                  <div className="mt-0.5 flex items-center gap-1.5 whitespace-nowrap text-xs text-muted">
                                    <span className="shrink-0 font-mono">{item.symbol}</span>
                                    {item.industry && <span className="shrink-0 whitespace-nowrap">· {item.industry}</span>}
                                  </div>
                                </td>
                                <td>
                                  <span className={`inline-block rounded border px-1.5 py-0.5 font-mono text-xs font-medium tabular-nums ${scoreToneClass(item.setup_score)}`}>
                                    {item.setup_score ?? '—'}
                                  </span>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums">{item.recent_boards} 板</td>
                                <td className="whitespace-nowrap font-mono tabular-nums">
                                  <div>{fmtPrice(item.close)}</div>
                                  <div className={`text-xs ${priceColorClass(item.change)}`}>{fmtPct(item.change)}</div>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums">
                                  <div className="text-foreground">
                                    {anchorLine} <span className={priceColorClass(anchorDist)}>{fmtPct(anchorDist)}</span>
                                  </div>
                                  <div className="text-xs text-muted">
                                    前高回撤 {item.pullback_from_high != null ? fmtPct(item.pullback_from_high, 1) : '—'}
                                  </div>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums">
                                  <div className={item.vol_ratio_5d != null && item.vol_ratio_5d <= 0.85 ? 'text-bull' : 'text-secondary'}>
                                    {item.vol_ratio_5d != null ? `${item.vol_ratio_5d.toFixed(2)}x` : '—'}
                                  </div>
                                  <div className="text-xs text-muted">{fmtBigNum(item.amount)}</div>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums text-secondary">
                                  {item.stop_buffer_ma30 != null ? fmtPct(item.stop_buffer_ma30) : '—'}
                                  <div className="text-xs text-muted">MA30 {fmtPrice(item.ma30)}</div>
                                </td>
                                <td onClick={event => event.stopPropagation()}>
                                  <div className="flex items-center gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined, navList })}
                                      className="rounded-btn border border-border px-2 py-1 text-xs text-secondary hover:border-accent hover:text-accent whitespace-nowrap"
                                    >
                                      看K线
                                    </button>
                                    <QuickWatchlistButton
                                      symbol={item.symbol}
                                      name={item.name}
                                      watched={isWatched}
                                      note={`低吸雷达 ${item.recent_boards}板回踩`}
                                      compact
                                    />
                                  </div>
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                      </div>
                    </div>

                    {selected && (
                      <DipBuyPlanCard
                        item={selected}
                        watched={watchedSymbols.has(selected.symbol)}
                        onSelectTheme={tag => setTheme(current => (current === tag ? '' : tag))}
                      />
                    )}
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
    </section>
  )
}
