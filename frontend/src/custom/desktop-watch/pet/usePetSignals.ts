import { useEffect, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, type WatchlistQuote } from '@/lib/api'
import { cnToday } from '@/lib/kline'
import { QK } from '@/lib/queryKeys'
import type { DesktopPetSettings } from '@/lib/desktopWatchBridge'
import { readEventCalendar } from '@/custom/event-calendar/data'
import type { PetSignal } from './contracts'
import { petSignal } from './signalHub'

const TRADING_REFRESH = 60_000
const SLOW_REFRESH = 300_000

export function usePetSignals(enabled: boolean, now: number, settings: DesktopPetSettings,
  quotes: WatchlistQuote[], emit: (signal: PetSignal) => void) {
  const today = cnToday(new Date(now))
  const common = { enabled, retry: false, staleTime: TRADING_REFRESH, refetchInterval: TRADING_REFRESH }
  const slow = { ...common, staleTime: SLOW_REFRESH, refetchInterval: SLOW_REFRESH }
  const moves = useQuery({ ...common, queryKey: QK.abnormalIntraday(500), queryFn: () => api.abnormalIntraday(500) })
  const edges = useQuery({ ...common, queryKey: QK.abnormalOverview(0.7, 200), queryFn: () => api.abnormalOverview(0.7, 200) })
  const regime = useQuery({ ...slow, queryKey: QK.regimeLatest, queryFn: api.regimeLatest })
  const mainline = useQuery({ ...slow, queryKey: QK.regimeMainline('concept'), queryFn: () => api.regimeMainline() })
  const calendar = useQuery({ ...slow, queryKey: QK.eventCalendar(today, 7), queryFn: ({ signal }) => readEventCalendar(7, signal) })
  const paper = useQuery({ ...common, enabled: enabled && settings.scope === 'paper',
    queryKey: QK.paperOverview(settings.paper_account), queryFn: () => api.paperOverview(settings.paper_account || undefined) })
  const seen = useRef<{ today: string; ids: Set<string> }>({ today: '', ids: new Set() })
  const trends = useRef<{ regime?: string; sector?: string; paper?: string; high?: number; drawdown: boolean }>({ drawdown: false })

  useEffect(() => {
    if (!enabled) return
    if (seen.current.today !== today) seen.current = { today, ids: new Set() }
    const once = (signal: PetSignal) => {
      if (seen.current.ids.has(signal.id)) return
      if (seen.current.ids.size >= 128) seen.current.ids.delete(seen.current.ids.values().next().value!)
      seen.current.ids.add(signal.id)
      emit(signal)
    }
    const stamp = Date.now()
    const watched = new Set(settings.scope === 'symbol' ? [settings.focus_symbol] : quotes.map(quote => quote.symbol))
    const allowed = (symbol: string) => settings.market_alerts || watched.has(symbol)
    const edge = edges.data?.includes_today && edges.data.cache_date === today &&
      edges.data.rows.find(row => row.max_closeness >= 0.7 && allowed(row.symbol))
    if (edge) once(petSignal('abnormal', `abnormal.deviation_edge:${edge.symbol}`, stamp, 75, 'panic', 'warn', 'alert_dot',
      '偏离预警', `${edge.name || edge.symbol} · ${Math.round(edge.max_closeness * 100)}%`, { kind: 'page', path: '/abnormal' }))
    const move = moves.data?.cache_date === today && moves.data.rows?.find(row => row.signals.length && allowed(row.symbol))
    if (move) once(petSignal('abnormal', `abnormal.intraday_move:${move.symbol}:${move.signals[0]}`, stamp, 70, 'alert', 'gold', 'flame',
      '盘中异动', move.name || move.symbol, { kind: 'stock', symbol: move.symbol }))

    const state = regime.data?.row?.state
    if (state && trends.current.regime && trends.current.regime !== state && state !== 'range') {
      const strong = state === 'strong' || state === 'lean_strong'
      once(petSignal('regime', `regime.${strong ? 'strong' : 'weak'}`, stamp, 30,
        strong ? 'bullish' : 'bearish', strong ? 'bull' : 'calm', 'none',
        strong ? '市场环境转偏强' : '市场环境转偏弱', '查看市场环境', { kind: 'page', path: '/regime' }))
    }
    if (state) trends.current.regime = state
    const sector = mainline.data?.rows.filter(row => row.rank === 1).reduce<{ date: string; member: string } | undefined>(
      (latest, row) => !latest || row.date > latest.date ? row : latest, undefined)?.member
    if (sector && trends.current.sector && sector !== trends.current.sector) once(petSignal(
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
    if (due) once(petSignal('calendar', 'calendar.verdict_due', stamp, 45, 'think', 'gold', 'clock',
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
  }, [enabled, today, settings, quotes, emit, moves.data, edges.data, regime.data, mainline.data, calendar.data, paper.data])
}
