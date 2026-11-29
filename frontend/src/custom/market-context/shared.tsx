import type { ReactNode } from 'react'
import { RefreshCw, type LucideIcon } from 'lucide-react'

export const num = (value?: number | null, decimals = 2) => value == null ? '—' :
  value.toLocaleString('zh-CN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })

export const yuan = (value?: number | null) => value == null ? '—' : `${num(value / 1e8)} 亿`

export function changeColor(value?: number | null) {
  return value == null || value === 0 ? 'text-muted' : value > 0 ? 'text-bull' : 'text-bear'
}

export function Change({ value, digits = 2, unit = '%' }: { value?: number | null; digits?: number; unit?: string }) {
  return <span className={`font-mono tabular-nums ${changeColor(value)}`}>
    {value == null ? '—' : `${value > 0 ? '+' : ''}${num(value, digits)}${unit}`}
  </span>
}

export function Widget({ title, icon: Icon, hint, busy, refresh, children, scroll = true }: {
  title: string; icon: LucideIcon; hint?: ReactNode; busy?: boolean; refresh?: () => void; children: ReactNode; scroll?: boolean
}) {
  return <section aria-label={title} className="flex h-full min-w-0 flex-col overflow-hidden rounded-card border border-border bg-surface">
    <header className="flex shrink-0 items-center gap-2 border-b border-border/70 px-3 py-2.5">
      <Icon aria-hidden="true" className="size-4 shrink-0 text-accent" />
      <h2 className="shrink-0 text-sm font-semibold text-foreground">{title}</h2>
      <span className="min-w-0 flex-1 truncate text-xs text-muted" title={typeof hint === 'string' ? hint : undefined}>{hint}</span>
      {refresh && <button type="button" aria-label={`刷新${title}`} title="刷新数据" onClick={refresh} disabled={busy}
        className="shrink-0 rounded-md p-1 text-muted hover:bg-elevated hover:text-foreground disabled:opacity-60">
        <RefreshCw aria-hidden="true" className={`size-3.5 ${busy ? 'animate-spin' : ''}`} />
      </button>}
    </header>
    <div className={`min-h-0 min-w-0 flex-1 space-y-3 p-3 ${scroll ? 'overflow-auto' : 'overflow-hidden'}`}>{children}</div>
  </section>
}

export function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return <section className="min-w-0 rounded-card border border-border/80 bg-base/50 p-2.5">
    <div className="mb-2 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
      <h3 className="text-xs font-semibold text-foreground">{title}</h3>
      {hint && <span className="text-[11px] text-muted">{hint}</span>}
    </div>
    {children}
  </section>
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-1 py-4 text-center text-xs text-muted">{children}</p>
}

export function Metric({ title, value, note }: { title: string; value: ReactNode; note?: ReactNode }) {
  return <div className="min-w-0 rounded-md border border-border/70 bg-elevated/40 px-2 py-1.5">
    <div className="text-[11px] text-muted">{title}</div>
    <div className="font-mono text-sm font-semibold tabular-nums text-foreground">{value}</div>
    {note && <div className="text-[11px] text-muted">{note}</div>}
  </div>
}
