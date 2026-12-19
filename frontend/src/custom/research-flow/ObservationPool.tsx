import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, RefreshCw } from 'lucide-react'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { Modal } from '@/components/Modal'
import { WatchlistImportDialog } from '@/components/WatchlistImportDialog'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type ObservationLabel, type ObservationTrend } from '@/lib/api'
import { fmtAssetPrice, fmtPct, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import {
  isTrendRisk,
  scoreDelta,
  SortableHeader,
  TREND_STATES,
  TrendBadge,
  TrendKpiStrip,
  TrendNavigation,
  type SortDirection,
} from './trendWorkbench'

type PoolSortKey = 'default' | 'score' | 'delta_5d' | 'change_pct' | 'price'
type QuickBucket = '' | 'strong_all' | 'risk_all' | 'unlabeled'

function LabelEditor({
  symbol,
  initial,
  existingCategories,
  existingTracks,
  onClose,
}: {
  symbol: string
  initial?: ObservationLabel
  existingCategories: string[]
  existingTracks: string[]
  onClose: () => void
}) {
  const queries = useQueryClient()
  const [categoryVal, setCategoryVal] = useState(initial?.category ?? '')
  const [trackVal, setTrackVal] = useState(initial?.track ?? '')

  const save = useMutation({
    mutationFn: (label: ObservationLabel) => api.saveResearchObservationLabel(symbol, label),
    onSuccess: data => {
      queries.setQueryData(QK.observationLabels, data)
      void queries.invalidateQueries({ queryKey: QK.trendWorkbench })
      onClose()
    },
  })

  return (
    <Modal labelledBy="observation-label-title" onClose={() => { if (!save.isPending) onClose() }}>
      <form
        className="space-y-4 p-5"
        onSubmit={event => {
          event.preventDefault()
          save.mutate({ category: categoryVal.trim(), track: trackVal.trim() })
        }}
      >
        <h2 id="observation-label-title" className="font-semibold">编辑分类与赛道 · {symbol}</h2>

        <div className="space-y-1.5">
          <label className="block text-sm">
            分类
            <input
              name="category"
              list="observation-category-list"
              maxLength={60}
              value={categoryVal}
              onChange={event => setCategoryVal(event.target.value)}
              placeholder="如：科技成长 / 顺周期 / 高股息"
              className="mt-1 block h-9 w-full rounded-input border border-border bg-base px-3"
            />
          </label>
          <datalist id="observation-category-list">
            {existingCategories.map(item => <option key={item} value={item} />)}
          </datalist>
          {existingCategories.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {existingCategories.slice(0, 8).map(item => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setCategoryVal(item)}
                  className={`rounded border px-2 py-0.5 text-xs ${
                    categoryVal === item ? 'border-accent bg-accent/10 text-accent' : 'border-border text-secondary hover:text-foreground'
                  }`}
                >
                  {item}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-1.5">
          <label className="block text-sm">
            细分赛道
            <input
              name="track"
              list="observation-track-list"
              maxLength={60}
              value={trackVal}
              onChange={event => setTrackVal(event.target.value)}
              placeholder="如：算力光模块 / 半导体设备"
              className="mt-1 block h-9 w-full rounded-input border border-border bg-base px-3"
            />
          </label>
          <datalist id="observation-track-list">
            {existingTracks.map(item => <option key={item} value={item} />)}
          </datalist>
        </div>

        {save.isError && <p role="alert" className="text-sm text-danger">分类保存失败，可重试。</p>}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            disabled={save.isPending}
            onClick={onClose}
            className="rounded-btn border border-border px-3 py-1.5 text-sm"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={save.isPending}
            className="rounded-btn bg-accent px-3 py-1.5 text-sm text-white disabled:opacity-50"
          >
            保存
          </button>
        </div>
      </form>
    </Modal>
  )
}

function ScoreCell({ trend }: { trend?: ObservationTrend }) {
  if (!trend) return <span className="text-secondary">—</span>
  return (
    <div>
      <div className="font-mono text-xs text-secondary">{trend.score_date ?? '—'}</div>
      {trend.score != null && (
        <div className="mt-1 flex items-center gap-2">
          <div className="h-1.5 w-16 overflow-hidden rounded-full bg-elevated">
            <div
              className={`h-full rounded-full ${
                trend.score >= 70 ? 'bg-bull' : trend.score < 45 ? 'bg-bear' : 'bg-accent'
              }`}
              style={{ width: `${trend.score}%` }}
            />
          </div>
          <span className="font-mono text-xs font-medium tabular-nums text-foreground">{trend.score}</span>
          {trend.delta_5d != null && (
            <span className={`font-mono text-xs tabular-nums ${priceColorClass(trend.delta_5d)}`}>
              ({scoreDelta(trend.delta_5d)})
            </span>
          )}
        </div>
      )}
    </div>
  )
}

export default function ObservationPool() {
  const [groupId, setGroupId] = useState('')
  const [search, setSearch] = useState('')
  const [state, setState] = useState('')
  const [quickBucket, setQuickBucket] = useState<QuickBucket>('')
  const [importOpen, setImportOpen] = useState(false)
  const [category, setCategory] = useState('')
  const [track, setTrack] = useState('')
  const [sortKey, setSortKey] = useState<PoolSortKey>('default')
  const [sortDir, setSortDir] = useState<SortDirection>('desc')
  const [editing, setEditing] = useState<string | null>(null)

  const watchlist = useQuery({ queryKey: QK.watchlist, queryFn: api.watchlistList })
  const groups = useQuery({ queryKey: QK.watchlistGroups, queryFn: api.watchlistGroups })
  const labels = useQuery({ queryKey: QK.observationLabels, queryFn: api.researchObservationLabels })
  const quotes = useQuery({
    queryKey: QK.watchlistQuotes(),
    queryFn: () => api.watchlistQuotes(),
    enabled: Boolean(watchlist.data?.symbols.length),
  })

  const allGroups = groups.data?.groups ?? []
  const selectedGroup = allGroups.some(group => group.id === groupId) ? groupId : ''
  const members = watchlist.data?.symbols ?? []
  const categories = [...new Set(members.flatMap(entry => labels.data?.items[entry.symbol]?.category || []))].sort()
  const selectedCategory = categories.includes(category) ? category : ''
  const allTracks = [...new Set(members.flatMap(entry => labels.data?.items[entry.symbol]?.track || []))].sort()
  const tracks = [...new Set(members.flatMap(entry => {
    const tags = labels.data?.items[entry.symbol]
    return tags?.track && (!selectedCategory || tags.category === selectedCategory) ? [tags.track] : []
  }))].sort()
  const selectedTrack = tracks.includes(track) ? track : ''

  const trends = useQuery({
    queryKey: QK.observationTrends(members.map(entry => entry.symbol)),
    queryFn: api.researchObservationTrends,
    enabled: members.length > 0,
    staleTime: 120_000,
  })
  const existingBySymbol = new Map(members.map(entry => [entry.symbol, entry.group_ids ?? []]))
  const quotesBySymbol = new Map(quotes.data?.quotes.map(quote => [quote.symbol, quote]))

  const poolStats = useMemo(() => {
    let labeled = 0
    let strong = 0
    let risk = 0
    let upCount = 0
    let quoteCount = 0
    let pctSum = 0

    for (const entry of members) {
      if (labels.data?.items[entry.symbol]?.category) labeled += 1
      const tr = trends.data?.items[entry.symbol]
      if (tr?.state === 'strong' || tr?.state === 'strengthening') strong += 1
      if (isTrendRisk(tr?.state)) risk += 1
      const q = quotesBySymbol.get(entry.symbol)
      if (q?.change_pct != null && Number.isFinite(q.change_pct)) {
        quoteCount += 1
        pctSum += q.change_pct
        if (q.change_pct > 0) upCount += 1
      }
    }

    return {
      total: members.length,
      labeled,
      strong,
      risk,
      upCount,
      quoteCount,
      avgPct: quoteCount > 0 ? pctSum / quoteCount : null,
    }
  }, [members, labels.data?.items, trends.data?.items, quotesBySymbol])

  const categoryStrength = useMemo(() => {
    const groupsMap = new Map<string, { count: number; scores: number[]; strong: number; pcts: number[] }>()
    for (const entry of members) {
      const cat = labels.data?.items[entry.symbol]?.category
      if (!cat) continue
      const bucket = groupsMap.get(cat) ?? { count: 0, scores: [], strong: 0, pcts: [] }
      bucket.count += 1
      const tr = trends.data?.items[entry.symbol]
      if (tr?.score != null) bucket.scores.push(tr.score)
      if (tr?.state === 'strong' || tr?.state === 'strengthening') bucket.strong += 1
      const q = quotesBySymbol.get(entry.symbol)
      if (q?.change_pct != null && Number.isFinite(q.change_pct)) bucket.pcts.push(q.change_pct)
      groupsMap.set(cat, bucket)
    }
    return [...groupsMap.entries()]
      .map(([name, info]) => ({
        name,
        count: info.count,
        avgScore: info.scores.length ? Math.round(info.scores.reduce((a, b) => a + b, 0) / info.scores.length) : null,
        strongRatio: info.count ? info.strong / info.count : 0,
        avgPct: info.pcts.length ? info.pcts.reduce((a, b) => a + b, 0) / info.pcts.length : null,
      }))
      .sort((a, b) => (b.avgScore ?? -1) - (a.avgScore ?? -1) || b.count - a.count)
  }, [members, labels.data?.items, trends.data?.items, quotesBySymbol])

  const rows = useMemo(() => {
    const query = search.trim().toLowerCase()
    const base = members.filter(entry => {
      const tr = trends.data?.items[entry.symbol]
      const tags = labels.data?.items[entry.symbol]
      const matchesBucket =
        quickBucket === ''
        || (quickBucket === 'strong_all' && (tr?.state === 'strong' || tr?.state === 'strengthening'))
        || (quickBucket === 'risk_all' && isTrendRisk(tr?.state))
        || (quickBucket === 'unlabeled' && !tags?.category)
      return (
        (!selectedGroup || entry.group_ids?.includes(selectedGroup))
        && (!state || tr?.state === state)
        && (!selectedCategory || tags?.category === selectedCategory)
        && (!selectedTrack || tags?.track === selectedTrack)
        && matchesBucket
        && `${entry.symbol} ${entry.name ?? ''} ${tags?.category ?? ''} ${tags?.track ?? ''}`.toLowerCase().includes(query)
      )
    })

    if (sortKey === 'default') return base

    const valOf = (symbol: string): number => {
      const tr = trends.data?.items[symbol]
      const q = quotesBySymbol.get(symbol)
      switch (sortKey) {
        case 'score':
          return tr?.score ?? -999
        case 'delta_5d':
          return tr?.delta_5d ?? -999
        case 'change_pct':
          return q?.change_pct ?? -999
        case 'price':
          return q?.price ?? -999
      }
    }

    return [...base].sort((a, b) => {
      const av = valOf(a.symbol)
      const bv = valOf(b.symbol)
      const diff = sortDir === 'asc' ? av - bv : bv - av
      return diff !== 0 ? diff : a.symbol.localeCompare(b.symbol)
    })
  }, [
    members,
    selectedGroup,
    state,
    selectedCategory,
    selectedTrack,
    quickBucket,
    search,
    sortKey,
    sortDir,
    trends.data?.items,
    labels.data?.items,
    quotesBySymbol,
  ])

  const navList = rows.map(({ symbol, name }) => ({ symbol, name }))

  function handleSort(column: string) {
    const typed = column as PoolSortKey
    if (sortKey === typed) setSortDir(dir => (dir === 'asc' ? 'desc' : 'asc'))
    else {
      setSortKey(typed)
      setSortDir('desc')
    }
  }

  async function refresh() {
    const [current] = await Promise.all([watchlist.refetch(), groups.refetch(), labels.refetch()])
    if (current.data?.symbols.length) {
      await Promise.all([quotes.refetch(), trends.refetch()])
    }
  }

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="趋势观察池" subtitle="按本地日线评估趋势 · 赛道主线景气度聚合 · 行情与评分日期分别显示" />
      <TrendNavigation />
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-3 text-sm">
        <label className="sr-only" htmlFor="research-observation-group">观察分组</label>
        <select
          id="research-observation-group"
          value={selectedGroup}
          onChange={event => setGroupId(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部自选</option>
          {allGroups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
        </select>
        <select
          aria-label="观察池分类"
          value={selectedCategory}
          onChange={event => { setCategory(event.target.value); setTrack('') }}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部分类</option>
          {categories.map(value => <option key={value}>{value}</option>)}
        </select>
        <select
          aria-label="观察池赛道"
          value={selectedTrack}
          onChange={event => setTrack(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部赛道</option>
          {tracks.map(value => <option key={value}>{value}</option>)}
        </select>
        <input
          aria-label="搜索观察池"
          placeholder="搜索代码 / 名称 / 赛道"
          value={search}
          onChange={event => setSearch(event.target.value)}
          className="h-9 w-40 rounded-input border border-border bg-surface px-3 sm:w-48"
        />
        <select
          aria-label="趋势状态筛选"
          value={state}
          onChange={event => setState(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部趋势状态</option>
          {Object.entries(TREND_STATES).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button
          type="button"
          onClick={() => setImportOpen(true)}
          disabled={!watchlist.data || !groups.data}
          className="inline-flex h-9 items-center gap-1.5 rounded-btn bg-accent px-3 text-white disabled:opacity-50"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />导入自选
        </button>
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={watchlist.isFetching || groups.isFetching || quotes.isFetching || trends.isFetching}
          className="inline-flex h-9 items-center gap-1.5 rounded-btn border border-border px-3 disabled:opacity-50"
        >
          <RefreshCw className="h-4 w-4" aria-hidden="true" />刷新
        </button>
        <Link to="/watchlist" className="px-2 text-accent hover:underline">管理自选和分组</Link>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto px-5 py-4">
        {(watchlist.isError || groups.isError || quotes.isError || trends.isError || labels.isError) && (
          <p role="alert" className="mb-3 text-sm text-danger">部分数据读取失败，可点击刷新重试。</p>
        )}
        {watchlist.isPending ? (
          <p role="status" className="text-sm text-secondary">正在读取观察池…</p>
        ) : (
          <>
            {members.length > 0 && (
              <>
                <TrendKpiStrip
                  items={[
                    {
                      label: '观察池总数 / 已分类',
                      value: `${poolStats.total} / ${poolStats.labeled}`,
                      hint: poolStats.total ? `分类覆盖率 ${Math.round((poolStats.labeled / poolStats.total) * 100)}%` : '',
                      onClick: () => setQuickBucket(cur => (cur === 'unlabeled' ? '' : 'unlabeled')),
                      active: quickBucket === 'unlabeled',
                    },
                    {
                      label: '转强 + 强势标的',
                      value: poolStats.strong,
                      hint: poolStats.total ? `占观察池 ${Math.round((poolStats.strong / poolStats.total) * 100)}%（点击过滤）` : '',
                      tone: 'bull',
                      onClick: () => setQuickBucket(cur => (cur === 'strong_all' ? '' : 'strong_all')),
                      active: quickBucket === 'strong_all',
                    },
                    {
                      label: '走弱或破位警报',
                      value: poolStats.risk,
                      hint: '结构转差或跌破关键位（点击过滤）',
                      tone: poolStats.risk > 0 ? 'bear' : 'default',
                      onClick: () => setQuickBucket(cur => (cur === 'risk_all' ? '' : 'risk_all')),
                      active: quickBucket === 'risk_all',
                    },
                    {
                      label: '今日上涨家数 / 均值',
                      value: `${poolStats.upCount}/${poolStats.quoteCount}`,
                      hint: poolStats.avgPct != null ? `池内平均涨跌 ${fmtPct(poolStats.avgPct)}` : '等待报价读取',
                      tone: poolStats.avgPct != null && poolStats.avgPct > 0 ? 'bull' : poolStats.avgPct != null && poolStats.avgPct < 0 ? 'bear' : 'default',
                    },
                  ]}
                />

                {categoryStrength.length > 0 && (
                  <div className="mb-4">
                    <div className="mb-2 flex items-center justify-between text-xs text-secondary">
                      <span>主线分类景气度总览（点击卡片过滤）</span>
                      {selectedCategory && (
                        <button type="button" onClick={() => setCategory('')} className="text-accent hover:underline">
                          清除分类筛选
                        </button>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {categoryStrength.map(cat => {
                        const active = selectedCategory === cat.name
                        return (
                          <button
                            key={cat.name}
                            type="button"
                            aria-pressed={active}
                            onClick={() => { setCategory(cur => (cur === cat.name ? '' : cat.name)); setTrack('') }}
                            className={`rounded-card border px-3 py-2 text-left text-xs transition-colors ${
                              active ? 'border-accent bg-accent/10' : 'border-border bg-surface hover:border-accent/50'
                            }`}
                          >
                            <div className="flex items-center gap-2 font-medium text-foreground">
                              <span>{cat.name}</span>
                              <span className="font-mono text-muted">{cat.count}只</span>
                            </div>
                            <div className="mt-1 flex items-center gap-2 font-mono tabular-nums text-[11px]">
                              <span className="text-secondary">均分 {cat.avgScore ?? '—'}</span>
                              <span className="text-bull">强势 {Math.round(cat.strongRatio * 100)}%</span>
                              {cat.avgPct != null && (
                                <span className={priceColorClass(cat.avgPct)}>{fmtPct(cat.avgPct, 1)}</span>
                              )}
                            </div>
                          </button>
                        )
                      })}
                    </div>
                  </div>
                )}

                <div className="mb-3 flex flex-wrap items-center gap-2">
                  {[
                    { id: '' as QuickBucket, label: '全部' },
                    { id: 'strong_all' as QuickBucket, label: '转强 + 强势' },
                    { id: 'risk_all' as QuickBucket, label: '走弱 + 破位' },
                    { id: 'unlabeled' as QuickBucket, label: '仅未分类' },
                  ].map(opt => (
                    <button
                      key={opt.id || 'all'}
                      type="button"
                      aria-pressed={quickBucket === opt.id}
                      onClick={() => setQuickBucket(opt.id)}
                      className={`rounded-btn border px-2.5 py-1 text-xs ${
                        quickBucket === opt.id
                          ? 'border-accent bg-accent/10 text-accent'
                          : 'border-border text-secondary hover:text-foreground'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </>
            )}

            {Object.values(trends.data?.items ?? {}).some(t => t.state === 'insufficient') && (
              <DataRecoveryHint
                compact
                className="mb-3"
                message="部分标的历史日 K 不足，趋势状态显示为「数据不足」。"
                actions={[{ label: '前往同步日 K', to: '/data?open=daily' }]}
              />
            )}

            {watchlist.data && rows.length === 0 ? (
              <p className="text-sm text-secondary">{members.length ? '当前分组或搜索条件下暂无标的。' : '观察池为空，可导入自选开始观察。'}</p>
            ) : rows.length > 0 && (
              <div className="flex min-h-[24rem] flex-1 flex-col overflow-hidden rounded-card border border-border bg-surface">
                <div className="table-scroll min-h-0 flex-1 !max-h-none">
                <table className="w-full min-w-[880px] text-xs">
                  <thead className="border-b border-border bg-elevated text-secondary">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 text-left font-medium">证券</th>
                      <th scope="col" className="px-4 py-2.5 text-left font-medium">分类与赛道</th>
                      <th scope="col" className="px-4 py-2.5 text-left font-medium">分组</th>
                      <th scope="col" className="px-4 py-2.5 text-left font-medium">趋势状态</th>
                      <th scope="col" className="px-4 py-2.5 text-left font-medium">日线覆盖</th>
                      <SortableHeader label="评分 / 5日" sortKey="score" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                      <SortableHeader label="原始报价" sortKey="price" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                      <SortableHeader label="涨跌幅" sortKey="change_pct" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                      <th scope="col" className="px-4 py-2.5 text-left font-medium">行情日期</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {rows.map(entry => {
                      const quote = quotesBySymbol.get(entry.symbol)
                      const trend = trends.data?.items[entry.symbol]
                      const tags = labels.data?.items[entry.symbol]
                      const names = allGroups.filter(group => entry.group_ids?.includes(group.id)).map(group => group.name)
                      return (
                        <tr key={entry.symbol}>
                          <td className="px-4 py-2.5">
                            <button
                              type="button"
                              className="text-accent hover:underline"
                              onClick={() => openStockPreview({ symbol: entry.symbol, name: entry.name, navList })}
                            >
                              {entry.name || entry.symbol}
                            </button>
                            {entry.name && <span className="ml-2 text-xs text-muted">{entry.symbol}</span>}
                          </td>
                          <td className="px-4 py-2.5 text-sm">
                            <div>{tags?.category || '未分类'}</div>
                            {tags?.track && <div className="text-xs text-muted">{tags.track}</div>}
                            <button
                              type="button"
                              onClick={() => setEditing(entry.symbol)}
                              disabled={!labels.data}
                              aria-label={`编辑 ${entry.symbol} 分类与赛道`}
                              className="text-xs text-accent hover:underline disabled:opacity-50"
                            >
                              编辑
                            </button>
                          </td>
                          <td className="px-4 py-2.5">{names.join('、') || '—'}</td>
                          <td className="px-4 py-2.5">
                            {trend ? <TrendBadge state={trend.state} /> : <span className="text-xs text-secondary">{trends.isError ? '评分读取失败' : '评分加载中'}</span>}
                          </td>
                          <td className="px-4 py-2.5 text-secondary">
                            {trend && trend.state !== 'unsupported' ? `${trend.bars} 根 · 权重 ${trend.coverage_pct}%` : '—'}
                          </td>
                          <td className="px-3 py-2.5 text-secondary">
                            <ScoreCell trend={trend} />
                          </td>
                          <td className="px-4 py-2.5 font-mono tabular-nums">{fmtAssetPrice(quote?.price, quote?.asset_type)}</td>
                          <td className={`px-4 py-2.5 font-mono tabular-nums ${priceColorClass(quote?.change_pct)}`}>{fmtPct(quote?.change_pct)}</td>
                          <td className="px-4 py-2.5 text-secondary">{quote?.quote_freshness.data_date || '—'}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {importOpen && (
        <WatchlistImportDialog
          open
          onClose={() => setImportOpen(false)}
          groupId={selectedGroup || null}
          groups={allGroups}
          existingBySymbol={existingBySymbol}
        />
      )}
      {editing && (
        <LabelEditor
          key={editing}
          symbol={editing}
          initial={labels.data?.items[editing]}
          existingCategories={categories}
          existingTracks={allTracks}
          onClose={() => setEditing(null)}
        />
      )}
    </section>
  )
}
