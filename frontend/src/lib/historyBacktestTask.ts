import { useSyncExternalStore } from 'react'
import type {
  HistoryBacktestResult,
  HistoryBacktestStrategyItem,
} from './api'

export interface HistoryBacktestProgress {
  phase?: 'prepare' | 'running'
  stage?: string
  done: number
  total: number
  percent: number | null
  strategy_id?: string
  strategy_name?: string
  item?: HistoryBacktestStrategyItem
}

export interface HistoryBacktestParams {
  strategy_ids?: string[] | null
  symbols?: string[] | null
  start: string
  end: string
  entry_fill: 'open_t+1' | 'close_t'
  exit_fill: 'open_t+1' | 'close_t'
  commission_pct: number
  stamp_tax_pct: number
  slippage_bps: number
  max_positions: number
  max_exposure_pct: number
  initial_capital: number
  position_sizing: 'equal' | 'score_weight'
  mode: 'position' | 'full'
  holding_days: number
  asset_type: 'stock' | 'etf'
  price_basis: 'qfq' | 'hfq'
  regime_filter?: { states?: string[]; min_score?: number } | null
  match_regime_label?: boolean
  force?: boolean
}

export interface HistoryBacktestTask {
  id: number
  isPending: boolean
  progress: HistoryBacktestProgress | null
  items: HistoryBacktestStrategyItem[]
  result: HistoryBacktestResult | null
  error: string | null
  reconnecting: boolean
  params: HistoryBacktestParams | null
  queryString: string
}

const MAX_RECONNECT_ATTEMPTS = 4

let current: HistoryBacktestTask | null = null
const listeners = new Set<() => void>()
let taskSeq = 0
let eventSource: EventSource | null = null

function emit() {
  listeners.forEach(fn => fn())
}

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

function getSnapshot() {
  return current
}

function getServerSnapshot() {
  return null
}

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v != null && v !== '') sp.set(k, String(v))
  }
  return sp.toString()
}

export function startHistoryBacktest(params: HistoryBacktestParams): void {
  if (eventSource) {
    eventSource.close()
    eventSource = null
  }
  const requestId = `hb_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  const qs = buildQuery({
    strategy_ids: params.strategy_ids?.length ? params.strategy_ids.join(',') : undefined,
    symbols: params.symbols?.length ? params.symbols.join(',') : undefined,
    start: params.start,
    end: params.end,
    matching: params.entry_fill,
    entry_fill: params.entry_fill,
    exit_fill: params.exit_fill,
    commission_pct: params.commission_pct,
    stamp_tax_pct: params.stamp_tax_pct,
    slippage_bps: params.slippage_bps,
    max_positions: params.max_positions,
    max_exposure_pct: params.max_exposure_pct,
    initial_capital: params.initial_capital,
    position_sizing: params.position_sizing,
    mode: params.mode,
    holding_days: params.holding_days,
    asset_type: params.asset_type,
    price_basis: params.price_basis,
    regime_filter: params.regime_filter ? JSON.stringify(params.regime_filter) : undefined,
    match_regime_label: params.match_regime_label || undefined,
    force: params.force ? '1' : undefined,
    request_id: requestId,
  })
  const id = ++taskSeq
  current = {
    id,
    isPending: true,
    progress: {
      phase: 'prepare',
      stage: '正在连接历史回测引擎…',
      done: 0,
      total: 0,
      percent: null,
    },
    items: [],
    result: null,
    error: null,
    reconnecting: false,
    params,
    queryString: qs,
  }
  emit()

  const url = `/api/backtest/history-batch/stream?${qs}`
  void connectSSE(id, url)
}

async function connectSSE(id: number, url: string): Promise<void> {
  try {
    const probe = await fetch(url, { headers: { Accept: 'text/event-stream' } })
    if (!probe.ok) {
      let message = `历史回测请求失败 (${probe.status})`
      try {
        message = (await probe.json())?.detail ?? message
      } catch { /* ignore */ }
      await probe.body?.cancel().catch(() => {})
      if (current?.id === id) {
        current = { ...current, isPending: false, error: message, reconnecting: false }
        emit()
      }
      return
    }
    await probe.body?.cancel().catch(() => {})
  } catch { /* fall through to EventSource */ }

  if (current?.id !== id) return
  const es = new EventSource(url)
  eventSource = es
  let reconnectAttempts = 0

  es.onopen = () => {
    reconnectAttempts = 0
    if (current?.id === id && current.reconnecting) {
      current = { ...current, reconnecting: false }
      emit()
    }
  }

  es.addEventListener('progress', (e: MessageEvent) => {
    if (current?.id !== id) return
    reconnectAttempts = 0
    try {
      const prog = JSON.parse(e.data) as HistoryBacktestProgress
      let nextItems = current.items
      if (prog.item) {
        const idx = nextItems.findIndex(it => it.strategy_id === prog.item!.strategy_id)
        if (idx >= 0) {
          nextItems = [...nextItems]
          nextItems[idx] = prog.item
        } else {
          nextItems = [...nextItems, prog.item]
        }
      }
      current = { ...current, progress: prog, items: nextItems, reconnecting: false }
      emit()
    } catch { /* ignore */ }
  })

  es.addEventListener('done', (e: MessageEvent) => {
    if (current?.id !== id) return
    try {
      const result = JSON.parse(e.data) as HistoryBacktestResult
      current = {
        ...current,
        isPending: false,
        result,
        items: result.items ?? current.items,
        progress: current.progress
          ? {
              ...current.progress,
              done: result.items?.length ?? current.progress.done,
              total: result.items?.length ?? current.progress.total,
              percent: 100,
              stage: '历史回测完成',
            }
          : null,
        error: null,
        reconnecting: false,
      }
      emit()
    } catch {
      current = { ...current, isPending: false, error: '历史回测结果解析失败', reconnecting: false }
      emit()
    }
    es.close()
    eventSource = null
  })

  es.addEventListener('error', (e: MessageEvent) => {
    if (current?.id !== id) return
    if (e.data) {
      try {
        const msg = JSON.parse(e.data)?.message ?? '历史回测失败'
        current = { ...current, isPending: false, error: msg, reconnecting: false }
        emit()
      } catch {
        current = { ...current, isPending: false, error: '历史回测失败', reconnecting: false }
        emit()
      }
      es.close()
      eventSource = null
      return
    }
    reconnectAttempts += 1
    if (reconnectAttempts > MAX_RECONNECT_ATTEMPTS) {
      es.close()
      eventSource = null
      current = { ...current, isPending: false, reconnecting: false, error: '连接中断，请重试' }
      emit()
      return
    }
    current = { ...current, reconnecting: true }
    emit()
  })
}

export function stopHistoryBacktest(): void {
  const qs = current?.queryString ?? ''
  if (eventSource) {
    eventSource.close()
    eventSource = null
  }
  if (qs) {
    void fetch('/api/backtest/history-batch/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ qs }),
    }).catch(() => {})
  }
  if (current) {
    current = { ...current, isPending: false, reconnecting: false, error: '历史回测已取消' }
    emit()
  }
}

export function hydrateHistoryBacktestResult(
  result: HistoryBacktestResult,
  params?: HistoryBacktestParams | null,
): void {
  if (eventSource) {
    eventSource.close()
    eventSource = null
  }
  const id = ++taskSeq
  current = {
    id,
    isPending: false,
    progress: null,
    items: result.items ?? [],
    result,
    error: null,
    reconnecting: false,
    params: params ?? current?.params ?? null,
    queryString: '',
  }
  emit()
}

export function useHistoryBacktestTask(): HistoryBacktestTask | null {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
}
