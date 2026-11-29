import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

function safeLink(url: string): string | undefined {
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : undefined
  } catch { return undefined }
}

function Column({ symbol, name, kind, provider }: { symbol: string; name: string; kind: 'announcements' | 'news'; provider: string }) {
  const title = kind === 'announcements' ? '公告' : '新闻'
  const query = useQuery({ queryKey: QK.stockMessages(symbol, kind, provider, name), queryFn: () => api.stockMessages(symbol, kind, name), staleTime: 300_000, retry: false })
  return <section className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-lg border border-border bg-surface">
    <div className="flex shrink-0 items-center justify-between border-b border-border px-4 py-3"><h3 className="text-sm font-semibold text-foreground">{title}</h3><button type="button" className="text-xs text-accent disabled:opacity-50" disabled={query.isFetching} onClick={() => query.refetch()}>刷新</button></div>
    <div aria-label={`${title}内容`} className="min-h-0 flex-1 overflow-y-auto">
    {kind === 'news' && <p className="px-4 pt-3 text-xs text-muted">搜索结果相关性请以原文为准</p>}
    {query.isLoading ? <p role="status" className="p-4 text-xs text-muted">加载中…</p> : query.isError ? <p role="alert" className="p-4 text-xs text-danger">加载失败：{(query.error as Error).message}</p> : !query.data?.items.length ? <p className="p-4 text-xs text-muted">暂无{title}</p> : <ul className="divide-y divide-border">{query.data.items.map((item, index) => {
      const href = safeLink(item.url)
      return <li key={`${item.id}-${index}`} className="px-4 py-3 text-xs">{href ? <a href={href} target="_blank" rel="noopener noreferrer" className="break-words text-foreground hover:text-accent">{item.title}</a> : <span className="break-words text-foreground">{item.title}</span>}<div className="mt-1.5 text-muted">{item.source}{item.published_at && ` · ${item.published_at}`}</div></li>
    })}</ul>}
    </div>
  </section>
}

export function StockMessages({ symbol, name }: { symbol: string; name?: string }) {
  const qc = useQueryClient()
  const matrix = useQuery({ queryKey: QK.capabilityMatrix, queryFn: api.capabilityMatrix, staleTime: 0, refetchOnMount: 'always' })
  const reload = useMutation({ mutationFn: api.reloadDataSources, onSuccess: () => qc.invalidateQueries({ queryKey: QK.capabilityMatrix }) })
  const cap = matrix.data?.capabilities.find(c => c.id === 'stock_messages')
  if (matrix.isLoading || (matrix.isFetching && !cap)) return <p role="status" className="text-xs text-muted">正在检查消息数据源…</p>
  if (matrix.isError) return <div className="text-xs text-danger">无法检查消息数据源。 <button type="button" onClick={() => matrix.refetch()}>重试</button></div>
  if (!cap?.usable) return <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
    <span>{cap ? '个股消息数据源不可用，请在设置 → 数据源选择 A 股公开数据。' : '当前后端尚未提供个股消息能力，请重启后端并重新检测。'}</span>
    <button type="button" className="text-accent" disabled={reload.isPending} onClick={() => reload.mutate()}>重新加载数据源</button>
    {reload.isError && <span role="alert" className="text-danger">数据源重新加载失败</span>}
  </div>
  return <div className="grid min-h-0 flex-1 grid-cols-1 grid-rows-2 gap-3 md:grid-cols-2 md:grid-rows-1"><Column symbol={symbol} name={name ?? ''} kind="announcements" provider={cap.effective} /><Column symbol={symbol} name={name ?? ''} kind="news" provider={cap.effective} /></div>
}
