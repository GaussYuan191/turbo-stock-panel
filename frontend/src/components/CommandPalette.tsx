import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Compass, Search, TrendingUp } from 'lucide-react'
import { api } from '@/lib/api'
import { getNavigationEntries } from '@/lib/navigation'
import { openStockPreview } from '@/extensions/stockPreview'
import { cn } from '@/lib/cn'
import { Modal } from './Modal'

/**
 * 全局 Ctrl+P / Cmd+P 快速跳转命令面板（避开 AI 助手的 Ctrl+K）：
 * - 即时过滤所有核心/扩展导航页面
 * - 防抖检索股票/ETF/指数并直开 StockPreviewDialog（含仓位体检）
 */
export function CommandPalette() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [debounced, setDebounced] = useState('')
  const [activeIdx, setActiveIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'p') {
        e.preventDefault()
        setOpen(prev => {
          const next = !prev
          if (next) {
            setQuery('')
            setDebounced('')
            setActiveIdx(0)
          }
          return next
        })
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query.trim()), 180)
    return () => clearTimeout(timer)
  }, [query])

  const navPages = useMemo(() => {
    const entries = getNavigationEntries()
    const kw = query.trim().toLowerCase()
    const filtered = kw
      ? entries.filter(e => e.label.toLowerCase().includes(kw) || e.to.toLowerCase().includes(kw))
      : entries
    return filtered.slice(0, 8)
  }, [query])

  const searchQuery = useQuery({
    queryKey: ['cmd-palette-search', debounced],
    queryFn: () => api.instrumentSearch(debounced, 10, 'stock,etf,index'),
    enabled: open && debounced.length > 0,
    staleTime: 60_000,
  })

  const symbols = searchQuery.data?.results ?? []
  const items = useMemo(
    () => [
      ...navPages.map(p => ({ kind: 'page' as const, key: p.to, label: p.label, sub: p.to })),
      ...symbols.map(s => ({
        kind: 'symbol' as const,
        key: s.symbol,
        label: s.name || s.symbol,
        sub: s.symbol,
      })),
    ],
    [navPages, symbols],
  )

  useEffect(() => {
    setActiveIdx(0)
  }, [query, items.length])

  const execute = (item: (typeof items)[number]) => {
    setOpen(false)
    if (item.kind === 'page') {
      navigate(item.key)
    } else {
      openStockPreview({ symbol: item.key, name: item.label })
    }
  }

  if (!open) return null

  return (
    <Modal
      ariaLabel="全局命令面板"
      initialFocusRef={inputRef}
      panelClassName="w-[92vw] max-w-xl bg-surface border border-border rounded-card shadow-2xl overflow-hidden"
      onClose={() => setOpen(false)}
    >
      <div className="w-full">
        <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
          <Search className="h-4 w-4 text-muted shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'ArrowDown') {
                e.preventDefault()
                setActiveIdx(i => Math.min(items.length - 1, i + 1))
              } else if (e.key === 'ArrowUp') {
                e.preventDefault()
                setActiveIdx(i => Math.max(0, i - 1))
              } else if (e.key === 'Enter' && items[activeIdx]) {
                e.preventDefault()
                execute(items[activeIdx])
              }
            }}
            placeholder="输入页面名称、股票代码或简称…（Esc 关闭）"
            className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted outline-none"
          />
          <kbd className="rounded border border-border bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-muted">
            Ctrl+P
          </kbd>
        </div>

        <div className="max-h-80 overflow-y-auto p-1.5">
          {items.length === 0 ? (
            <div className="py-8 text-center text-xs text-muted">未找到匹配的页面或标的</div>
          ) : (
            items.map((item, idx) => (
              <button
                key={`${item.kind}:${item.key}`}
                type="button"
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={() => execute(item)}
                className={cn(
                  'flex w-full items-center justify-between gap-3 rounded-btn px-3 py-2 text-left text-xs transition-colors cursor-pointer',
                  idx === activeIdx ? 'bg-accent/15 text-accent' : 'text-foreground hover:bg-elevated',
                )}
              >
                <span className="flex items-center gap-2 min-w-0">
                  {item.kind === 'page' ? (
                    <Compass className="h-3.5 w-3.5 shrink-0 opacity-70" />
                  ) : (
                    <TrendingUp className="h-3.5 w-3.5 shrink-0 opacity-70" />
                  )}
                  <span className="truncate font-medium">{item.label}</span>
                </span>
                <span className="font-mono text-[10px] text-muted shrink-0">{item.sub}</span>
              </button>
            ))
          )}
        </div>
      </div>
    </Modal>
  )
}
