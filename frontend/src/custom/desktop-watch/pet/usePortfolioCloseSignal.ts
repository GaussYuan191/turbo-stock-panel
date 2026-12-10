import { useEffect, useRef } from 'react'
import { usePortfolioValuation } from '@/custom/research-flow/portfolioValuation'
import { cnToday } from '@/lib/kline'
import type { PetSignal } from './contracts'
import { portfolioCloseSignal, type PortfolioCloseSettings } from './portfolioSignals'
import { CLOSE_SETTLE_MS } from './marketSession'

const LAST_CLOSE = 'tsp-desktop-pet-portfolio-close-date'

export function usePortfolioCloseSignal(enabled: boolean, tradingDay: boolean | null | undefined, now: number,
  thresholds: PortfolioCloseSettings, emit: (signal: PetSignal) => boolean, holdings?: ReadonlySet<string>) {
  const seen = useRef<string | null>()
  if (seen.current === undefined) {
    try { seen.current = localStorage.getItem(LAST_CLOSE) }
    catch { seen.current = null }
  }
  const date = cnToday(new Date(now))
  const close = Date.parse(`${date}T15:00:00+08:00`)
  const observing = enabled && tradingDay === true && now >= close + CLOSE_SETTLE_MS && now < close + 45 * 60_000 && seen.current !== date
  const { lots, quotes, rows } = usePortfolioValuation(observing, 'closing')

  useEffect(() => {
    if (!observing || !lots.isSuccess || !quotes.isSuccess || seen.current === date) return
    const activeRows = holdings ? rows.filter(row => holdings.has(row.holding.symbol)) : rows
    const signal = portfolioCloseSignal(activeRows, date, close, Date.now(), thresholds)
    if (!signal || !emit(signal)) return
    seen.current = date
    try { localStorage.setItem(LAST_CLOSE, date) }
    catch { /* In-memory deduplication still applies in this window. */ }
  }, [observing, lots.isSuccess, quotes.isSuccess, rows, date, close, now, thresholds, emit, holdings])
}
