import { useQuery } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { api, type ObservationTrendState } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

export const TREND_STATES: Record<ObservationTrendState, [string, string]> = {
  strengthening: ['正在转强', 'text-bull'],
  strong: ['保持强势', 'text-accent'],
  stable: ['结构稳定', 'text-secondary'],
  weakening: ['趋势走弱', 'text-warning'],
  broken: ['结构破坏', 'text-bear'],
  insufficient: ['数据不足', 'text-muted'],
  unsupported: ['仅评估个股', 'text-muted'],
}

export function isTrendRisk(state?: ObservationTrendState) {
  return state === 'broken' || state === 'weakening'
}

export function useTrendWorkbench() {
  return useQuery({
    queryKey: QK.trendWorkbench,
    queryFn: api.researchTrendWorkbench,
    staleTime: 120_000,
    refetchOnMount: 'always',
  })
}

export function TrendBadge({ state }: { state: ObservationTrendState }) {
  const [label, color] = TREND_STATES[state]
  return <span className={`whitespace-nowrap rounded border border-border bg-elevated/40 px-1.5 py-0.5 text-xs ${color}`}>{label}</span>
}

export function scoreDelta(value?: number | null) {
  return value == null ? '—' : `${value > 0 ? '+' : ''}${value}`
}

export interface KpiCardItem {
  label: string
  value: string | number
  hint?: string
  tone?: 'default' | 'bull' | 'bear' | 'warning' | 'accent'
  active?: boolean
  onClick?: () => void
}

const KPI_TONE_CLASS: Record<NonNullable<KpiCardItem['tone']>, string> = {
  default: 'text-foreground',
  bull: 'text-bull',
  bear: 'text-bear',
  warning: 'text-warning',
  accent: 'text-accent',
}

export function TrendKpiStrip({ items }: { items: KpiCardItem[] }) {
  return (
    <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map(item => {
        const toneClass = KPI_TONE_CLASS[item.tone ?? 'default']
        const baseClass = `rounded-card border bg-surface px-3.5 py-3 text-left transition-colors ${
          item.active
            ? 'border-accent bg-accent/10'
            : item.onClick
              ? 'border-border hover:border-accent/50 hover:bg-elevated/40 cursor-pointer'
              : 'border-border'
        }`
        const inner = (
          <>
            <div className="text-xs text-secondary">{item.label}</div>
            <div className={`mt-1 font-mono text-lg font-semibold tabular-nums ${toneClass}`}>{item.value}</div>
            {item.hint && <div className="mt-0.5 truncate text-xs text-muted">{item.hint}</div>}
          </>
        )
        return item.onClick ? (
          <button
            key={item.label}
            type="button"
            aria-pressed={item.active}
            onClick={item.onClick}
            className={baseClass}
          >
            {inner}
          </button>
        ) : (
          <div key={item.label} className={baseClass}>
            {inner}
          </div>
        )
      })}
    </div>
  )
}

export type SortDirection = 'asc' | 'desc'

export function SortableHeader({
  label,
  sortKey,
  activeKey,
  sortDir,
  onSort,
  align = 'left',
}: {
  label: string
  sortKey: string
  activeKey: string
  sortDir: SortDirection
  onSort: (key: string) => void
  align?: 'left' | 'right'
}) {
  const active = activeKey === sortKey
  const ariaSort = active ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'
  const Icon = !active ? ArrowUpDown : sortDir === 'asc' ? ArrowUp : ArrowDown
  return (
    <th scope="col" aria-sort={ariaSort} className={`whitespace-nowrap px-3 py-2.5 font-medium ${align === 'right' ? 'text-right' : 'text-left'}`}>
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className={`inline-flex items-center gap-1 rounded px-1 py-0.5 transition-colors hover:text-foreground ${active ? 'text-accent' : 'text-secondary'}`}
      >
        <span>{label}</span>
        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      </button>
    </th>
  )
}

const trendPages = [
  ['趋势观察池', '/research/observation'],
  ['趋势雷达', '/research/trend-radar'],
  ['趋势事件', '/research/trend-events'],
  ['首阴回踩', '/research/first-yin'],
  ['低吸雷达', '/research/dip-buy'],
  ['持仓总览', '/research/portfolio'],
]

export function TrendNavigation() {
  return <nav aria-label="趋势战法" className="flex flex-wrap gap-1 border-b border-border px-5 pt-1 text-sm">
    {trendPages.map(([label, path]) => <NavLink key={path} to={path}
      className={({ isActive }) => `border-b-2 px-2.5 py-1.5 ${isActive ? 'border-accent text-accent' : 'border-transparent text-secondary hover:text-foreground'}`}>
      {label}
    </NavLink>)}
  </nav>
}
