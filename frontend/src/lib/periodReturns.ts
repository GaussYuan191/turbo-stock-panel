import type { PeriodReturnWindow, StrategyPeriodReturns } from './api'

interface EquityPoint {
  date: string
  value: number
}

function parseIsoDate(raw: string): string | null {
  const s = String(raw || '').slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(s) ? s : null
}

function mondayOf(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d))
  const weekday = (dt.getUTCDay() + 6) % 7 // Monday = 0, Sunday = 6
  dt.setUTCDate(dt.getUTCDate() - weekday)
  return dt.toISOString().slice(0, 10)
}

function firstOfMonth(iso: string): string {
  return `${iso.slice(0, 7)}-01`
}

/**
 * Compute day / week / month returns from an equity curve.
 * Mirrors backend `app.backtest.history_batch.compute_period_returns`.
 * All ratios are decimal ratios (e.g. 0.035 == 3.5%).
 */
export function computePeriodReturns(
  equityCurve: readonly { date: string; value: number }[] | null | undefined,
  initialCapital: number,
): StrategyPeriodReturns {
  if (!equityCurve?.length || !Number.isFinite(initialCapital) || initialCapital <= 0) {
    return { as_of: null, day: null, week: null, month: null }
  }

  const parsed: EquityPoint[] = []
  for (const row of equityCurve) {
    const date = parseIsoDate(row?.date)
    const value = Number(row?.value)
    if (date && Number.isFinite(value)) {
      parsed.push({ date, value })
    }
  }
  if (!parsed.length) {
    return { as_of: null, day: null, week: null, month: null }
  }

  parsed.sort((a, b) => a.date.localeCompare(b.date))
  const points: EquityPoint[] = []
  for (const pt of parsed) {
    if (points.length && points[points.length - 1].date === pt.date) {
      points[points.length - 1] = pt
    } else {
      points.push(pt)
    }
  }

  const latest = points[points.length - 1]
  const buildWindow = (boundary: string, isDay = false): PeriodReturnWindow => {
    let baseEquity: number
    let startDate: string
    let partial = false
    if (isDay) {
      baseEquity = points.length >= 2 ? points[points.length - 2].value : initialCapital
      startDate = latest.date
    } else {
      let prev: EquityPoint | null = null
      for (let i = points.length - 1; i >= 0; i--) {
        if (points[i].date < boundary) {
          prev = points[i]
          break
        }
      }
      const inPeriod = points.find(p => p.date >= boundary)
      baseEquity = prev ? prev.value : initialCapital
      startDate = inPeriod ? inPeriod.date : latest.date
      partial = !prev && points[0].date > boundary
    }
    const pnl = latest.value - baseEquity
    const ret = baseEquity > 0 ? pnl / baseEquity : null
    return {
      return: ret !== null && Number.isFinite(ret) ? ret : null,
      pnl: Number.isFinite(pnl) ? pnl : null,
      start_date: startDate,
      end_date: latest.date,
      base_equity: Number.isFinite(baseEquity) ? baseEquity : null,
      end_equity: Number.isFinite(latest.value) ? latest.value : null,
      partial,
    }
  }

  return {
    as_of: latest.date,
    day: buildWindow(latest.date, true),
    week: buildWindow(mondayOf(latest.date)),
    month: buildWindow(firstOfMonth(latest.date)),
  }
}

export function periodStartBoundary(asOf: string | null | undefined, period: 'all' | 'month' | 'week' | 'day'): string | null {
  if (!asOf || period === 'all') return null
  const iso = parseIsoDate(asOf)
  if (!iso) return null
  if (period === 'day') return iso
  if (period === 'week') return mondayOf(iso)
  return firstOfMonth(iso)
}
