import { useQuery } from '@tanstack/react-query'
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

const trendPages = [
  ['持仓总览', '/research/portfolio'],
  ['趋势雷达', '/research/trend-radar'],
  ['趋势事件', '/research/trend-events'],
  ['观察池', '/research/observation'],
]

export function TrendNavigation() {
  return <nav aria-label="长线趋势" className="flex flex-wrap gap-1 border-b border-border px-5 pt-1 text-sm">
    {trendPages.map(([label, path]) => <NavLink key={path} to={path}
      className={({ isActive }) => `border-b-2 px-2.5 py-1.5 ${isActive ? 'border-accent text-accent' : 'border-transparent text-secondary hover:text-foreground'}`}>
      {label}
    </NavLink>)}
  </nav>
}
