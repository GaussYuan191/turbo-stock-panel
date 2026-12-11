import { useEffect, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, type WatchlistQuote } from '@/lib/api'
import { cnToday } from '@/lib/kline'
import { QK } from '@/lib/queryKeys'
import type { DesktopPetSettings } from '@/lib/desktopWatchBridge'
import { readEventCalendar } from '@/custom/event-calendar/data'
import type { ValuedHolding } from '@/custom/research-flow/portfolioValuation'
import type { PetManifest, PetSignal } from './contracts'
import { advanceDefense, advanceHoldingDrops, gardenBreadth, gardenIndexDivergence, gardenStockSignals,
  SHANGHAI_COMPOSITE, type GardenIndexPoint } from './gardenSignals'
import { gardenTrading, shanghaiTime, type gardenSession } from './marketSession'
import { petSignal } from './signalHub'

const TRADING_REFRESH = 60_000
const SLOW_REFRESH = 300_000
const DEFENSE_INDEX = [SHANGHAI_COMPOSITE]

interface GardenInputs {
  phase: ReturnType<typeof gardenSession>
  tradingDay?: boolean | null
  registered?: ReadonlySet<string>
  holdings: ValuedHolding[]
  indexDivergence?: boolean
  skin?: PetManifest
}

export function usePetSignals(enabled: boolean, now: number, settings: DesktopPetSettings,
  quotes: WatchlistQuote[], emit: (signal: PetSignal) => boolean, garden?: GardenInputs, personalOnly = false) {
  const today = cnToday(new Date(now))
  const common = { enabled, retry: false, staleTime: TRADING_REFRESH, refetchInterval: TRADING_REFRESH }
  const slow = { ...common, staleTime: SLOW_REFRESH, refetchInterval: SLOW_REFRESH }
  const trading = !garden || gardenTrading(garden.phase)
  const moves = useQuery({ ...common, enabled: enabled && trading, queryKey: QK.abnormalIntraday(500), queryFn: () => api.abnormalIntraday(500) })
  const edges = useQuery({ ...common, queryKey: QK.abnormalOverview(0.7, 200), queryFn: () => api.abnormalOverview(0.7, 200) })
  const regime = useQuery({ ...slow, enabled: enabled && !personalOnly, queryKey: QK.regimeLatest, queryFn: api.regimeLatest })
  const mainline = useQuery({ ...slow, enabled: enabled && !personalOnly, queryKey: QK.regimeMainline('concept'), queryFn: () => api.regimeMainline() })
  const calendar = useQuery({ ...slow, queryKey: QK.eventCalendar(today, 7), queryFn: ({ signal }) => readEventCalendar(7, signal) })
  const paper = useQuery({ ...common, enabled: enabled && settings.scope === 'paper',
    queryKey: QK.paperOverview(settings.paper_account), queryFn: () => api.paperOverview(settings.paper_account || undefined) })
  const indexEnabled = Boolean(garden && enabled && trading && settings.market_alerts)
  const index = useQuery({ queryKey: QK.indexQuotesFor(DEFENSE_INDEX), queryFn: () => api.indexQuotes(DEFENSE_INDEX),
    enabled: indexEnabled, retry: false, staleTime: 15_000, refetchInterval: indexEnabled ? 20_000 : false })
  const defense = useRef<{ date: string; target: number; points: GardenIndexPoint[] }>()
  const holdingPrices = useRef(new Map<string, GardenIndexPoint[]>())
  const seen = useRef<{ today: string; ids: Set<string> }>({ today: '', ids: new Set() })
  const trends = useRef<{ regime?: string; sector?: string; paper?: string; high?: number; drawdown: boolean }>({ drawdown: false })

  useEffect(() => {
    if (!enabled) {
      holdingPrices.current.clear()
      defense.current = undefined
      return
    }
    if (seen.current.today !== today) seen.current = { today, ids: new Set() }
    const once = (signal: PetSignal) => {
      if (seen.current.ids.has(signal.id)) return
      if (!emit(signal)) return
      if (seen.current.ids.size >= 128) seen.current.ids.delete(seen.current.ids.values().next().value!)
      seen.current.ids.add(signal.id)
    }
    const stamp = Date.now()
    const watched = new Set(settings.scope === 'symbol' ? [settings.focus_symbol] : quotes.map(quote => quote.symbol))
    const allowed = (symbol: string) => settings.market_alerts || watched.has(symbol)
    if (garden && trading) {
      const permitted = settings.scope === 'symbol' ? (symbol: string) => symbol === settings.focus_symbol
        : () => settings.scope !== 'paper'
      const holdings = garden.holdings.filter(row => permitted(row.holding.symbol))
      const stockSignals = gardenStockSignals(
        moves.isSuccess && moves.data?.cache_date === today ? moves.data.rows ?? [] : [],
        quotes.filter(row => permitted(row.symbol)), holdings,
        garden.registered, stamp, garden.skin)
      const drops = advanceHoldingDrops(holdingPrices.current, holdings, stamp)
      holdingPrices.current = drops.history
      const candidates = [...stockSignals, ...drops.signals].sort((a, b) => b.priority - a.priority)
      candidates.some(emit)
    } else holdingPrices.current.clear()
    if (indexEnabled) {
      const target = settings.defense_point ?? 3000
      const points = defense.current?.date === today && defense.current.target === target ? defense.current.points : []
      const next = advanceDefense(points, index.isSuccess ? index.data?.rows[0] : undefined, stamp, target)
      defense.current = { date: today, target, points: next.samples }
      if (next.signal) emit(next.signal)
    } else defense.current = undefined
    const time = shanghaiTime(now)
    if (garden && settings.market_alerts && garden.tradingDay === true &&
      (trading || (time >= '15:01' && time < '15:45'))) {
      const breadth = gardenBreadth(regime.isSuccess ? regime.data?.row : undefined, today, stamp)
      if (breadth) once(breadth)
    }
    if (indexEnabled && garden?.indexDivergence && settings.scope === 'group' && index.isSuccess) {
      const divergence = gardenIndexDivergence(index.data.rows[0], garden.holdings, today, stamp)
      if (divergence) once(divergence)
    }

    const edge = trading && edges.data?.includes_today && edges.data.cache_date === today &&
      edges.data.rows.find(row => row.max_closeness >= 0.7 && allowed(row.symbol))
    if (edge) once(petSignal('abnormal', `abnormal.deviation_edge:${edge.symbol}`, stamp, 75, 'panic', 'warn', 'alert_dot',
      '偏离预警', `${edge.name || edge.symbol} · ${Math.round(edge.max_closeness * 100)}%`, { kind: 'page', path: '/abnormal' }))
    const move = !garden && moves.data?.cache_date === today && moves.data.rows?.find(row => row.signals.length && allowed(row.symbol))
    if (move) once(petSignal('abnormal', `abnormal.intraday_move:${move.symbol}:${move.signals[0]}`, stamp, 70, 'alert', 'gold', 'flame',
      '盘中异动', move.name || move.symbol, { kind: 'stock', symbol: move.symbol }))

    const state = !personalOnly ? regime.data?.row?.state : undefined
    if (trading && state && trends.current.regime && trends.current.regime !== state && state !== 'range') {
      const strong = state === 'strong' || state === 'lean_strong'
      once(petSignal('regime', `regime.${strong ? 'strong' : 'weak'}`, stamp, 30,
        strong ? 'bullish' : 'bearish', strong ? 'bull' : 'calm', 'none',
        strong ? '市场环境转偏强' : '市场环境转偏弱', '查看市场环境', { kind: 'page', path: '/regime' }))
    }
    if (state) trends.current.regime = state
    const sector = !personalOnly && mainline.data?.rows.filter(row => row.rank === 1).reduce<{ date: string; member: string } | undefined>(
      (latest, row) => !latest || row.date > latest.date ? row : latest, undefined)?.member
    if (trading && sector && trends.current.sector && sector !== trends.current.sector) once(petSignal(
      'regime', `regime.mainline_shift:${sector}`, stamp, 29, 'think', 'gold', 'book',
      '主线线索更新', sector, { kind: 'page', path: '/regime' }))
    if (sector) trends.current.sector = sector

    const date = new Date(`${today}T00:00:00Z`)
    date.setUTCDate(date.getUTCDate() + 3)
    const deadline = date.toISOString().slice(0, 10)
    const event = calendar.data?.events.find(row => row.symbol && watched.has(row.symbol) &&
      row.date >= today && row.date <= deadline && ['disclosure', 'lockup', 'dividend'].includes(row.kind))
    if (event) once(petSignal('calendar', `calendar.upcoming_event:${event.symbol}:${event.date}:${event.kind}`, stamp, 40,
      'study', 'calm', 'clock', '自选日程提醒', `${event.name} · ${event.date} ${event.title}`, { kind: 'page', path: '/event-calendar' }))
    const due = calendar.data?.verdicts.due.length
    if (due && !personalOnly) once(petSignal('calendar', 'calendar.verdict_due', stamp, 45, 'think', 'gold', 'clock',
      '判据待复核', `${due} 条研究论点等待裁决`, { kind: 'page', path: '/event-calendar' }))

    const account = settings.scope === 'paper' && paper.data?.initialized ? paper.data : undefined
    if (!account?.account_id || account.estimating || account.total == null || !Number.isFinite(account.total)) return
    if (trends.current.paper !== account.account_id) {
      trends.current = { ...trends.current, paper: account.account_id, high: account.total, drawdown: false }
      return
    }
    const high = trends.current.high ?? account.total
    if (account.total > high) {
      trends.current.high = account.total
      once(petSignal('paper', 'paper.pnl_high', stamp, 48, 'cheer', 'gold', 'flame',
        '模拟盘净值创新高', account.account_name || '当前模拟账户', { kind: 'page', path: '/paper' }))
    }
    const drawdown = high > 0 ? (high - account.total) / high : 0
    if (!trends.current.drawdown && drawdown >= settings.plunge / 100) {
      trends.current.drawdown = true
      once(petSignal('paper', 'paper.drawdown_warn', stamp, 80, 'panic', 'warn', 'ice',
        '模拟盘回撤提醒', `较本次观察峰值回撤 ${(drawdown * 100).toFixed(1)}%`, { kind: 'page', path: '/paper' }))
    }
    if (drawdown < settings.plunge / 200) trends.current.drawdown = false
  }, [enabled, today, settings, quotes, emit, moves.data, moves.isSuccess, edges.data, regime.data, regime.isSuccess,
    mainline.data, calendar.data, paper.data, trading, indexEnabled, index.data, index.isSuccess, garden, now, personalOnly])
}
