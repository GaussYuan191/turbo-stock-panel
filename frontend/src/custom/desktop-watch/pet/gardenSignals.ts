import type { AbnormalIntradayRow, IndexQuote, RegimeRow, WatchlistQuote } from '@/lib/api'
import { advanceQuoteFreshness } from '@/lib/quote-freshness'
import { fmtPct } from '@/lib/format'
import { portfolioAmount, summarizePortfolio, type ValuedHolding } from '@/custom/research-flow/portfolioValuation'
import type { PetActionSlot, PetManifest, PetSignal } from './contracts'
import { withGardenReaction } from './gardenReactions'
import { EXTREME_COOLDOWN, PET_PRIORITY, QUOTE_COOLDOWN } from './marketSession'
import { petSignal } from './signalHub'

export const SHANGHAI_COMPOSITE = '000001.SH'
export type GardenIndexPoint = { time: number; price: number }

export function freshGardenQuote(quote: WatchlistQuote, now: number) {
  return quote.quote_freshness.quote_ts != null &&
    advanceQuoteFreshness(quote.quote_freshness, now - quote.quote_freshness.checked_at).state === 'live'
}

export function gardenIndexDivergence(index: IndexQuote | undefined, rows: ValuedHolding[], date: string, now: number) {
  const time = index?.timestamp
  const price = index?.last_price ?? index?.close
  const previous = index?.prev_close
  if (index?.symbol !== SHANGHAI_COMPOSITE || time == null || !Number.isFinite(time) ||
    time < now - 90_000 || time > now + 1000 || price == null || !Number.isFinite(price) ||
    previous == null || !Number.isFinite(previous) || previous <= 0) return
  const indexRatio = (price - previous) / previous
  const threshold = 0.003
  if (indexRatio < threshold || !rows.length || rows.some(row => row.holding.qty <= 0 ||
    row.date !== date || !row.quote || !freshGardenQuote(row.quote, now))) return
  const { dailyChange, previousValue, changeCount } = summarizePortfolio(rows, date)
  if (changeCount !== rows.length || dailyChange == null || !Number.isFinite(dailyChange) ||
    !Number.isFinite(previousValue) || previousValue <= 0) return
  const holdingRatio = dailyChange / previousValue
  if (holdingRatio > -threshold) return
  const signal = petSignal('portfolio', `garden.index_divergence:${date}`, now, PET_PRIORITY.market,
    'idle', 'none', 'none', '上证上涨，持仓走弱', `上证 ${fmtPct(indexRatio)} · 持仓 ${fmtPct(holdingRatio)}`,
    { kind: 'page', path: '/research/portfolio' })
  if (signal.decision.bubble) signal.decision.bubble.detail = `持仓当日 ${portfolioAmount(dailyChange)} 元`
  signal.decision.sequence = ['garden_index_gap', 'garden_tea']
  return signal
}

export function gardenStockSignals(moves: AbnormalIntradayRow[], watch: WatchlistQuote[], holdings: ValuedHolding[],
  registered: ReadonlySet<string> | undefined, now: number, skin?: PetManifest): PetSignal[] {
  const live = new Map<string, WatchlistQuote>()
  const held = new Set(holdings.filter(row => row.holding.qty > 0).map(row => row.holding.symbol))
  for (const quote of [...watch, ...holdings.flatMap(row => row.quote ?? [])]) {
    if (quote.asset_type !== 'stock' || !freshGardenQuote(quote, now)) continue
    if ((live.get(quote.symbol)?.quote_freshness.quote_ts ?? 0) <= quote.quote_freshness.quote_ts!) live.set(quote.symbol, quote)
  }

  const signals: PetSignal[] = []
  for (const row of moves) {
    const quote = live.get(row.symbol)
    if (!quote) continue
    const name = quote.name || row.name || row.symbol
    const inHoldings = held.has(row.symbol)
    const down = row.signals.includes('limit_down')
    const up = row.signals.includes('limit_up')
    const broken = row.signals.includes('broken')
    if (down || up || broken) {
      const kind = down ? 'down' : broken ? 'broken' : 'up'
      const slot: PetActionSlot = down || broken ? 'panic' : 'rocket'
      const event = petSignal('alert', `garden.board:${kind}:${row.symbol}`, now, broken ? 100 : PET_PRIORITY.extreme,
        slot, kind === 'up' ? 'bull' : 'warn', kind === 'up' ? 'flame' : 'alert_dot',
        down ? '跌停提醒' : broken ? '炸板提醒' : '涨停提醒', name, { kind: 'stock', symbol: row.symbol }, EXTREME_COOLDOWN)
      if (down) event.decision.sequence = [inHoldings ? 'icu' : 'find_good_news']
      if (kind === 'broken') event.decision.sequence = ['broken_board']
      if (kind === 'up') event.decision.sequence = [inHoldings ? 'boss_chair'
        : registered && !registered.has(row.symbol) ? 'missed_rocket' : 'rocket_rise']
      signals.push(kind === 'broken' ? withGardenReaction(event, skin, 'garden_board_break') : event)
    } else if (row.signals.includes('volume_surge') && quote.change_pct != null && quote.change_pct >= 0.03) {
      const event = petSignal('abnormal', `garden.volume_rally:${row.symbol}`, now, PET_PRIORITY.market + 5,
        'rocket', 'bull', 'flame', '放量上涨', `${name} ${fmtPct(quote.change_pct)}`,
        { kind: 'stock', symbol: row.symbol }, QUOTE_COOLDOWN)
      event.decision.sequence = ['rocket_rise']
      signals.push(event)
    }
  }
  for (const row of holdings) {
    const quote = row.quote
    const ratio = row.returns.returnRatio
    const cost = row.holding.averageCost
    if (!quote || quote.asset_type !== 'stock' || !freshGardenQuote(quote, now) || cost == null || ratio == null || ratio > -0.05 ||
      quote.price == null || quote.change_amount == null || quote.price - quote.change_amount < cost) continue
    const event = petSignal('portfolio', `garden.below_cost:${quote.symbol}`, now, PET_PRIORITY.market + 5, 'bearish',
      'bear', 'ice', '持仓跌破登记成本', `${quote.name || quote.symbol} · 浮动收益率 ${fmtPct(ratio)}`,
      { kind: 'page', path: '/research/portfolio' }, QUOTE_COOLDOWN)
    signals.push(withGardenReaction(event, skin, 'garden_peak_hold'))
  }
  return signals.sort((a, b) => b.priority - a.priority)
}

export function advanceHoldingDrops(history: Map<string, GardenIndexPoint[]>, holdings: ValuedHolding[], now: number) {
  const next = new Map<string, GardenIndexPoint[]>()
  const signals: PetSignal[] = []
  for (const { holding, quote } of holdings) {
    if (!quote || holding.qty <= 0 || quote.asset_type !== 'stock' || !freshGardenQuote(quote, now)) continue
    const price = quote.price
    const time = quote.quote_freshness.quote_ts!
    if (price == null || !Number.isFinite(price) || price <= 0) continue
    const recent = (history.get(quote.symbol) ?? []).filter(point => point.time >= time - 5 * 60_000)
    if ((recent.at(-1)?.time ?? 0) > time) {
      next.set(quote.symbol, recent)
      continue
    }
    const points = [...recent.filter(point => point.time < time), { time, price }].slice(-12)
    next.set(quote.symbol, points)
    const peak = Math.max(price, ...points.map(point => point.price))
    const drop = price / peak - 1
    if (drop > -0.05) continue
    const event = petSignal('portfolio', `garden.holding_drop:${quote.symbol}`, now, PET_PRIORITY.extreme - 5,
      'alert', 'warn', 'ice', '持仓股快速回落', `${quote.name || quote.symbol} · 5 分钟内较观测高点 ${fmtPct(drop)}`,
      { kind: 'stock', symbol: quote.symbol }, EXTREME_COOLDOWN)
    event.decision.sequence = ['find_good_news']
    signals.push(event)
  }
  return { history: next, signals }
}

export function advanceDefense(samples: GardenIndexPoint[], quote: IndexQuote | undefined, now: number, target: number) {
  const time = quote?.timestamp
  const price = quote?.last_price ?? quote?.close
  if (quote?.symbol !== SHANGHAI_COMPOSITE || time == null || price == null ||
    !Number.isFinite(time) || !Number.isFinite(price) || time < now - 90_000 || time > now + 1000 ||
    Math.abs(price - target) > 20) return { samples: [], signal: undefined }
  if (samples.length && time <= samples.at(-1)!.time) return { samples, signal: undefined }
  const recent = [...samples, { time, price }].filter(point => point.time >= time - 5 * 60_000).slice(-16)
  const sides = recent.map(point => Math.sign(point.price - target)).filter(Boolean)
  const crossings = sides.slice(1).filter((side, index) => side !== sides[index]).length
  if (crossings < 2) return { samples: recent, signal: undefined }
  const signal = petSignal('regime', `garden.defense:${target}`, now, PET_PRIORITY.extreme,
    'alert', 'warn', 'alert_dot', `${target} 点关口反复拉锯`, `上证指数 ${price.toFixed(2)} 点`,
    { kind: 'page', path: '/regime' }, EXTREME_COOLDOWN)
  if (target === 3000) signal.decision.sequence = ['defend_3000']
  return { samples: recent, signal }
}

export function gardenBreadth(row: Pick<RegimeRow, 'date' | 'up_count' | 'down_count'> | null | undefined, date: string, now: number) {
  if (!row || row.date !== date) return
  const down = row.down_count >= 4500
  if (!down && !(row.up_count >= 4000)) return
  const signal = petSignal('regime', `garden.breadth:${down ? 'down' : 'up'}`, now, PET_PRIORITY.extreme,
    down ? 'bearish' : 'rocket', down ? 'bear' : 'bull', 'none',
    down ? '市场普跌' : '市场普涨', `${down ? '下跌' : '上涨'} ${down ? row.down_count : row.up_count} 家`,
    { kind: 'page', path: '/regime' }, EXTREME_COOLDOWN)
  signal.decision.sequence = down ? ['rooftop'] : ['bull_ride']
  return signal
}
