import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Plus, RefreshCw } from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { Modal } from '@/components/Modal'
import { WatchlistImportDialog } from '@/components/WatchlistImportDialog'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type ObservationLabel } from '@/lib/api'
import { fmtAssetPrice, fmtPct, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { TREND_STATES, TrendBadge, TrendNavigation } from './trendWorkbench'

function LabelEditor({ symbol, initial, onClose }: {
  symbol: string
  initial?: ObservationLabel
  onClose: () => void
}) {
  const queries = useQueryClient()
  const save = useMutation({
    mutationFn: (label: ObservationLabel) => api.saveResearchObservationLabel(symbol, label),
    onSuccess: data => {
      queries.setQueryData(QK.observationLabels, data)
      onClose()
    },
  })

  return <Modal labelledBy="observation-label-title" onClose={() => { if (!save.isPending) onClose() }}>
    <form className="space-y-4 p-5" onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      save.mutate({ category: String(fields.get('category')).trim(), track: String(fields.get('track')).trim() })
    }}>
      <h2 id="observation-label-title" className="font-semibold">编辑分类与赛道 · {symbol}</h2>
      <label className="block space-y-1.5 text-sm">分类
        <input name="category" maxLength={60} defaultValue={initial?.category}
          className="block h-9 w-full rounded-input border border-border bg-base px-3" />
      </label>
      <label className="block space-y-1.5 text-sm">细分赛道
        <input name="track" maxLength={60} defaultValue={initial?.track}
          className="block h-9 w-full rounded-input border border-border bg-base px-3" />
      </label>
      {save.isError && <p role="alert" className="text-sm text-danger">分类保存失败，可重试。</p>}
      <div className="flex justify-end gap-2">
        <button type="button" disabled={save.isPending} onClick={onClose}
          className="rounded-btn border border-border px-3 py-1.5 text-sm">取消</button>
        <button type="submit" disabled={save.isPending}
          className="rounded-btn bg-accent px-3 py-1.5 text-sm text-white disabled:opacity-50">保存</button>
      </div>
    </form>
  </Modal>
}

export default function ObservationPool() {
  const [groupId, setGroupId] = useState('')
  const [search, setSearch] = useState('')
  const [state, setState] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [category, setCategory] = useState('')
  const [track, setTrack] = useState('')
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
  const query = search.trim().toLowerCase()
  const rows = members.filter(entry =>
    (!selectedGroup || entry.group_ids?.includes(selectedGroup))
      && (!state || trends.data?.items[entry.symbol]?.state === state)
      && (!selectedCategory || labels.data?.items[entry.symbol]?.category === selectedCategory)
      && (!selectedTrack || labels.data?.items[entry.symbol]?.track === selectedTrack)
      && `${entry.symbol} ${entry.name ?? ''}`.toLowerCase().includes(query),
  )
  const navList = rows.map(({ symbol, name }) => ({ symbol, name }))

  async function refresh() {
    const [current] = await Promise.all([watchlist.refetch(), groups.refetch(), labels.refetch()])
    if (current.data?.symbols.length) {
      await Promise.all([quotes.refetch(), trends.refetch()])
    }
  }

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="长线趋势 · 观察池" subtitle="按本地日线评估趋势 · 行情与评分日期分别显示" />
      <TrendNavigation />
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-3 text-sm">
        <label className="sr-only" htmlFor="research-observation-group">观察分组</label>
        <select id="research-observation-group" value={selectedGroup} onChange={event => setGroupId(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-2">
          <option value="">全部自选</option>
          {allGroups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
        </select>
        <select aria-label="观察池分类" value={selectedCategory} onChange={event => { setCategory(event.target.value); setTrack('') }}
          className="h-9 rounded-input border border-border bg-surface px-2">
          <option value="">全部分类</option>
          {categories.map(value => <option key={value}>{value}</option>)}
        </select>
        <select aria-label="观察池赛道" value={selectedTrack} onChange={event => setTrack(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-2">
          <option value="">全部赛道</option>
          {tracks.map(value => <option key={value}>{value}</option>)}
        </select>
        <input aria-label="搜索观察池" placeholder="搜索代码或名称" value={search} onChange={event => setSearch(event.target.value)}
          className="h-9 w-36 rounded-input border border-border bg-surface px-3 sm:w-48" />
        <select aria-label="趋势状态筛选" value={state} onChange={event => setState(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-2">
          <option value="">全部趋势状态</option>
          {Object.entries(TREND_STATES).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button type="button" onClick={() => setImportOpen(true)} disabled={!watchlist.data || !groups.data}
          className="inline-flex h-9 items-center gap-1.5 rounded-btn bg-accent px-3 text-white disabled:opacity-50">
          <Plus className="h-4 w-4" aria-hidden="true" />导入自选
        </button>
        <button type="button" onClick={() => void refresh()} disabled={watchlist.isFetching || groups.isFetching || quotes.isFetching || trends.isFetching}
          className="inline-flex h-9 items-center gap-1.5 rounded-btn border border-border px-3 disabled:opacity-50">
          <RefreshCw className="h-4 w-4" aria-hidden="true" />刷新
        </button>
        <Link to="/watchlist" className="px-2 text-accent hover:underline">管理自选和分组</Link>
      </div>
      <div className="min-h-0 flex-1 overflow-auto px-5 py-4">
        {(watchlist.isError || groups.isError || quotes.isError || trends.isError || labels.isError) && (
          <p role="alert" className="mb-3 text-sm text-danger">部分数据读取失败，可点击刷新重试。</p>
        )}
        {watchlist.isPending ? (
          <p role="status" className="text-sm text-secondary">正在读取观察池…</p>
        ) : watchlist.data && rows.length === 0 ? (
          <p className="text-sm text-secondary">{members.length ? '当前分组或搜索条件下暂无标的。' : '观察池为空，可导入自选开始观察。'}</p>
        ) : rows.length > 0 && (
          <div className="overflow-x-auto rounded-card border border-border bg-surface">
            <table className="w-full min-w-[830px] text-sm">
              <thead className="border-b border-border bg-elevated/40 text-secondary">
                <tr>{['证券', '分类与赛道', '分组', '趋势状态', '日线覆盖', '评分时点', '原始报价', '涨跌幅', '行情日期'].map(label => (
                  <th key={label} scope="col" className="px-4 py-2.5 text-left font-medium">{label}</th>
                ))}</tr>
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
                        <button type="button" className="text-accent hover:underline" onClick={() => openStockPreview({
                          symbol: entry.symbol, name: entry.name, navList,
                        })}>
                          {entry.name || entry.symbol}
                        </button>
                        {entry.name && <span className="ml-2 text-xs text-muted">{entry.symbol}</span>}
                      </td>
                      <td className="px-4 py-2.5 text-sm">
                        <div>{tags?.category || '未分类'}</div>
                        {tags?.track && <div className="text-xs text-muted">{tags.track}</div>}
                        <button type="button" onClick={() => setEditing(entry.symbol)} disabled={!labels.data}
                          aria-label={`编辑 ${entry.symbol} 分类与赛道`}
                          className="text-xs text-accent hover:underline disabled:opacity-50">编辑</button>
                      </td>
                      <td className="px-4 py-2.5">{names.join('、') || '—'}</td>
                      <td className="px-4 py-2.5">
                        {trend ? <TrendBadge state={trend.state} />
                          : <span className="text-xs text-secondary">{trends.isError ? '评分读取失败' : '评分加载中'}</span>}
                      </td>
                      <td className="px-4 py-2.5 text-secondary">
                        {trend && trend.state !== 'unsupported' ? `${trend.bars} 根 · 权重 ${trend.coverage_pct}%` : '—'}
                      </td>
                      <td className="px-4 py-2.5 text-secondary">
                        <div>{trend?.score_date ?? '—'}</div>
                        {trend?.score != null && <div className="whitespace-nowrap text-xs">评分 {trend.score}
                          {trend.delta_5d != null && ` · 5 交易日 ${trend.delta_5d > 0 ? '+' : ''}${trend.delta_5d}`}
                        </div>}
                      </td>
                      <td className="px-4 py-2.5 font-mono">{fmtAssetPrice(quote?.price, quote?.asset_type)}</td>
                      <td className={`px-4 py-2.5 font-mono ${priceColorClass(quote?.change_pct)}`}>{fmtPct(quote?.change_pct)}</td>
                      <td className="px-4 py-2.5 text-secondary">{quote?.quote_freshness.data_date || '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {importOpen && <WatchlistImportDialog open onClose={() => setImportOpen(false)}
        groupId={selectedGroup || null} groups={allGroups} existingBySymbol={existingBySymbol} />}
      {editing && <LabelEditor key={editing} symbol={editing} initial={labels.data?.items[editing]} onClose={() => setEditing(null)} />}
    </section>
  )
}
