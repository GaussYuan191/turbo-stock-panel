import { portfolioAmount, summarizePortfolio, type ValuedHolding } from '@/custom/research-flow/portfolioValuation'
import { fmtPct } from '@/lib/format'
import type { DesktopPetSettings } from '@/lib/desktopWatchBridge'
import type { PetActionSlot, PetSignal } from './contracts'
import { rallySequence } from './memes'
import { CLOSE_SETTLE_MS, PET_PRIORITY } from './marketSession'

export type PortfolioCloseSettings = Pick<DesktopPetSettings, 'plunge' | 'surge' | 'feast_gain'>
  & Partial<Pick<DesktopPetSettings, 'pet_id'>>

export function portfolioCloseSignal(rows: ValuedHolding[], date: string, close: number, now: number,
  { plunge, surge, feast_gain = 200, pet_id }: PortfolioCloseSettings): PetSignal | undefined {
  if (now < close + CLOSE_SETTLE_MS || !rows.length || rows.some(({ holding, date: rowDate, quote }) => {
    const freshness = quote?.quote_freshness
    return holding.qty <= 0 || rowDate !== date || !freshness || freshness.state !== 'historical' ||
      freshness.checked_at < close ||
      (freshness.quote_ts != null && freshness.quote_ts < close - freshness.max_age_ms)
  })) return

  const summary = summarizePortfolio(rows, date)
  if (summary.changeCount !== rows.length || summary.dailyChange == null ||
    !Number.isFinite(summary.dailyChange) || !Number.isFinite(summary.previousValue) || summary.previousValue <= 0) return
  const ratio = summary.dailyChange / summary.previousValue
  const lossThreshold = plunge / 100
  const loss = ratio <= -lossThreshold
  const profit = summary.profitCount === rows.length ? summary.profit : null
  const breakeven = profit != null && profit >= 0 && profit - summary.dailyChange < 0
  const cost = profit == null ? null : summary.previousValue + summary.dailyChange - profit
  const recoveredDeepLoss = profit != null && cost != null && cost > 0 &&
    Math.abs(profit / cost) <= 0.005 && (profit - summary.dailyChange) / cost < -0.15
  const feast = ratio >= surge / 100 || (feast_gain > 0 && summary.dailyChange >= feast_gain)
  if (!loss && !breakeven && !recoveredDeepLoss && !feast) return

  let sequence: readonly PetActionSlot[]
  if (loss) sequence = ratio < -0.07 ? ['noodles', 'icu'] : ['noodles']
  else if (recoveredDeepLoss) sequence = ['breakeven']
  else if (feast) {
    const bonus = rallySequence(date).find(slot => slot !== 'feast')
    // The tiger's stamp explicitly depicts a confirmed limit-up rather than an ordinary rally.
    sequence = ['feast', bonus === 'boss_chair' && pet_id === 'tsp-zhenpan-tiger' ? 'count_cash' : bonus ?? 'count_cash']
  } else sequence = []
  const recovered = recoveredDeepLoss || breakeven

  return {
    id: `portfolio.close:${date}`, category: 'portfolio', priority: loss ? PET_PRIORITY.extreme : PET_PRIORITY.market + 10, ts: now,
    decision: {
      slot: loss ? 'bearish' : 'cheer',
      ...(sequence.length ? { sequence } : {}),
      overlay: loss ? { halo: 'bear', badge: 'ice' } : { halo: recovered ? 'gold' : 'bull', badge: 'none' },
      bubble: {
        title: recoveredDeepLoss ? '持仓接近登记成本' : breakeven ? '收盘持仓回本' : `收盘持仓 ${fmtPct(ratio)}`,
        body: `当日 ${portfolioAmount(summary.dailyChange)} 元`,
        detail: profit == null ? '浮动盈亏覆盖不全' : `浮动盈亏 ${portfolioAmount(profit)} 元`,
        level: loss ? 'info' : 'positive', ttlMs: 9500,
        route: { kind: 'page', path: '/research/portfolio' },
      },
    },
  }
}
