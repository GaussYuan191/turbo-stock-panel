import { Link } from 'react-router-dom'
import type { PersonalWatchSnapshot } from '@/lib/api'
import { fmtAssetPrice, fmtPct, priceColorClass } from '@/lib/format'
import { QuoteFreshnessBadge } from './QuoteFreshnessBadge'

interface Props {
  snapshot?: PersonalWatchSnapshot
  isError: boolean
  updatedAt: number
  focusPending: boolean
  onFocus: (symbol: string, focused: boolean) => void
  onPreview: (symbol: string, name: string) => void
}

export function WatchlistHoldings({ snapshot, isError, updatedAt, focusPending, onFocus, onPreview }: Props) {
  const holdings = snapshot?.targets.filter(target => target.qty > 0) ?? []
  const quotes = new Map(snapshot?.quotes?.map(quote => [quote.symbol, quote]))
  return (
    <section aria-label="我的持仓" className="mb-4 rounded-lg border border-border bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-2.5">
        <h2 className="text-sm font-semibold text-foreground">
          我的持仓 <span className="ml-1 text-xs font-normal text-muted">{snapshot ? holdings.length : ''}</span>
        </h2>
        <div className="flex items-center gap-3 text-xs">
          {holdings.length > 0 && <Link to="/lots" className="text-secondary hover:text-accent">管理持仓</Link>}
          <Link to="/lots?new=1" className="rounded-btn bg-accent/10 px-2.5 py-1.5 text-accent hover:bg-accent/20">登记持仓</Link>
        </div>
      </div>
      {isError && <p role="status" className="px-3 py-2 text-xs text-warning">
        持仓读取失败{snapshot && `，显示 ${new Date(updatedAt).toLocaleTimeString()} 的记录`}
      </p>}
      {!snapshot && !isError && <p className="px-3 py-3 text-xs text-muted">正在读取持仓…</p>}
      {snapshot && holdings.length === 0 && <p className="px-3 py-3 text-xs text-muted">暂无登记持仓</p>}
      {holdings.length > 0 && <div className="max-h-64 divide-y divide-border overflow-auto">
        {holdings.map(holding => {
          const quote = quotes.get(holding.symbol)
          const name = holding.name || quote?.name || holding.symbol
          return (
            <div key={holding.symbol} className="grid min-h-12 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 px-3 py-2 text-xs sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto_auto]">
              <div className="min-w-0">
                <button type="button" onClick={() => onPreview(holding.symbol, name)} className="truncate text-left font-medium text-foreground hover:text-accent">
                  {name} <span className="font-mono text-muted">{holding.symbol}</span>
                </button>
                {holding.saved && <span className="ml-2 whitespace-nowrap text-accent">已自选</span>}
              </div>
              <details className="order-3 min-w-0 text-secondary sm:order-none">
                <summary className="cursor-pointer">{holding.qty.toLocaleString()} 股 · {holding.accounts.length} 个账户</summary>
                {holding.accounts.map(account => <div key={account.name} className="break-words pl-3 text-muted">
                  {account.name} · {account.qty.toLocaleString()} 股
                </div>)}
              </details>
              <div className="flex items-center justify-end gap-2 whitespace-nowrap tabular-nums">
                <span>{fmtAssetPrice(quote?.price, quote?.asset_type)}</span>
                <span className={priceColorClass(quote?.change_pct)}>{fmtPct(quote?.change_pct)}</span>
                <QuoteFreshnessBadge freshness={quote?.quote_freshness} compact />
              </div>
              <button type="button" aria-pressed={holding.focused} disabled={focusPending}
                onClick={() => onFocus(holding.symbol, !holding.focused)}
                className="order-4 rounded-btn border border-border px-2 py-1 text-accent hover:bg-accent/10 disabled:opacity-50">
                {holding.focused ? '取消清仓后盯盘' : '清仓后继续盯盘'}
              </button>
            </div>
          )
        })}
      </div>}
    </section>
  )
}
