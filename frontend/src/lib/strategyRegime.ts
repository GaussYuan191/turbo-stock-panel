import type { StrategyValidationSummary } from './api'

export const REGIME_LABELS = ['稳健策略', '牛市进攻', '熊市防守', '震荡套利', '弱势待优化', '样本不足'] as const

export const REGIME_CLS_MAP: Record<string, string> = {
  稳健策略: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30',
  牛市进攻: 'bg-bull/10 text-bull border-bull/30',
  熊市防守: 'bg-indigo-500/10 text-indigo-700 dark:text-indigo-400 border-indigo-500/30',
  震荡套利: 'bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30',
  弱势待优化: 'bg-elevated text-muted border-border',
  样本不足: 'bg-elevated text-muted/80 border-border',
}

export const REGIME_SHORT_MAP: Record<string, string> = {
  稳健策略: '稳健',
  牛市进攻: '牛市',
  熊市防守: '熊市',
  震荡套利: '震荡',
  弱势待优化: '待优',
  样本不足: '不足',
}

export function regimeBadgeCls(label?: string | null): string {
  return label ? (REGIME_CLS_MAP[label] ?? REGIME_CLS_MAP.样本不足) : ''
}

export function regimeShortLabel(label?: string | null): string {
  return label ? (REGIME_SHORT_MAP[label] ?? label) : ''
}

export function buildRegimeTabs(
  items: readonly { regime_label?: string | null }[],
): { key: string; name: string; count: number }[] | null {
  const counts = new Map<string, number>()
  for (const item of items) {
    const lbl = item.regime_label
    if (lbl) counts.set(lbl, (counts.get(lbl) ?? 0) + 1)
  }
  if (counts.size === 0) return null
  const ordered: { key: string; name: string; count: number }[] = []
  for (const lbl of REGIME_LABELS) {
    const c = counts.get(lbl)
    if (c) ordered.push({ key: lbl, name: lbl, count: c })
  }
  for (const [lbl, c] of counts) {
    if (!REGIME_LABELS.includes(lbl as typeof REGIME_LABELS[number])) {
      ordered.push({ key: lbl, name: lbl, count: c })
    }
  }
  return ordered
}

export function compareByValidationReturn(
  a: { id: string; validation_summary?: StrategyValidationSummary | null },
  b: { id: string; validation_summary?: StrategyValidationSummary | null },
): number {
  const ra = a.validation_summary?.total_return_pct ?? -Infinity
  const rb = b.validation_summary?.total_return_pct ?? -Infinity
  if (rb !== ra) return rb - ra
  return a.id.localeCompare(b.id)
}

export function formatValidationTitle(
  regimeLabel?: string | null,
  vs?: StrategyValidationSummary | null,
): string | undefined {
  if (!regimeLabel) return undefined
  if (!vs) return `${regimeLabel}（设计假设，不是市场预测）｜本版暂无独立样本外验证`
  return `${regimeLabel} #${vs.regime_rank} | ${vs.period} | 累计 ${vs.total_return_pct != null ? `${vs.total_return_pct >= 0 ? '+' : ''}${vs.total_return_pct.toFixed(2)}%` : '—'} | 年化 ${vs.annual_return_pct != null ? `${vs.annual_return_pct >= 0 ? '+' : ''}${vs.annual_return_pct.toFixed(2)}%` : '—'} | 回撤 ${vs.max_drawdown_pct != null ? `${vs.max_drawdown_pct.toFixed(2)}%` : '—'} | Sharpe ${vs.sharpe != null ? vs.sharpe.toFixed(2) : '—'} | 胜率 ${vs.win_rate_pct != null ? `${vs.win_rate_pct.toFixed(1)}%` : '—'} | ${vs.n_trades}笔`
}
