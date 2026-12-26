import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { publishDesktopPetActivity } from '@/lib/desktopPetEvents'

export type DataSourceMode = 'real' | 'simulated'
export type BarInterval = '1m' | '5m' | '15m' | '30m' | '60m' | '1d'
export type TradingMode = 't1' | 'base_t' | 't0'
export type SymbolPool = 'market' | 'watchlist' | 'holdings'
export type ScenarioFilter =
  | 'any'
  | 'open_divergence'
  | 'breakout_pullback'
  | 'sharp_drop_rebound'
  | 'late_surge'

export interface IndicatorConfig {
  ma: boolean
  vwap?: boolean
  boll: boolean
  vol: boolean
  macd: boolean
}

export interface TrainingBar {
  open: number
  high: number
  low: number
  close: number
  volume: number
  day_idx?: number | null
  hhmm?: string | null
  prev_close?: number | null
  limit_up?: number | null
  limit_down?: number | null
}

export interface BlindBoxReveal {
  title: string
  desc: string
  symbol: string | null
  stock_name: string | null
  start_date: string | null
  end_date: string | null
}

export interface BlindBoxPayload {
  data_source: DataSourceMode
  bar_interval?: BarInterval
  scenario_key: string
  blind_box_label: string
  warmup_end: number
  bars: TrainingBar[]
  daily_context?: TrainingBar[]
  source_note?: string | null
  reveal: BlindBoxReveal
}

export interface StatBucket {
  count: number
  wins: number
  total_pnl: number
  avg_ret_pct: number
}

export interface TrainingRoundRecord {
  round_num: number
  data_source: DataSourceMode
  bar_interval?: BarInterval
  trading_mode?: TradingMode
  scenario_key: string
  blind_box_label: string
  reveal_title: string
  reveal_desc: string
  symbol: string | null
  stock_name: string | null
  start_date: string | null
  end_date: string | null
  start_equity: number
  end_equity: number
  strat_ret: number
  bench_ret: number
  win_rate: number
  trade_count: number
  max_dd: number
  payoff_ratio?: number | null
  expectancy_pct?: number | null
  profit_factor?: number | null
  total_fees?: number
  avg_mae_pct?: number | null
  avg_mfe_pct?: number | null
  stop_loss_hits?: number
  take_profit_hits?: number
  tag_stats?: Record<string, StatBucket>
  slot_stats?: Record<string, StatBucket>
  completed_at: string
}

export interface TrainingSessionRecord {
  id: string
  title: string
  description: string
  created_at: string
  planned_rounds: number
  initial_cash: number
  data_source: DataSourceMode
  bar_interval?: BarInterval
  trading_mode?: TradingMode
  symbol_pool?: SymbolPool
  scenario_filter?: ScenarioFilter
  fee_rate?: number
  stamp_duty?: number
  slippage_bps?: number
  default_stop_loss_pct?: number
  default_normalize: boolean
  default_indicators: IndicatorConfig
  rounds: TrainingRoundRecord[]
}

export interface KlineTrainingStatus {
  real_stock_count: number
  min_bars_required: number
  simulated_count: number
  minute_local_count?: number
  minute_30m_count?: number
  minute_simulated_count?: number
  minute_live_available?: boolean
  watchlist_count?: number
  holdings_count?: number
}

export interface ExportJournalInput {
  sessionId: string
  round_num?: number | null
  trade_date?: string
  insights?: string[]
  user_note?: string
}

export interface ExportJournalResponse {
  ok: boolean
  trade_date: string
  already_synced: boolean
  added_tags: string[]
  trade_notes_added: number
}

export interface CreateSessionInput {
  title: string
  description: string
  planned_rounds: number
  initial_cash: number
  data_source: DataSourceMode
  bar_interval?: BarInterval
  trading_mode?: TradingMode
  symbol_pool?: SymbolPool
  scenario_filter?: ScenarioFilter
  fee_rate?: number
  stamp_duty?: number
  slippage_bps?: number
  default_stop_loss_pct?: number
  default_normalize: boolean
  default_indicators: IndicatorConfig
}

export interface CreateRoundInput {
  round_num: number
  data_source: DataSourceMode
  bar_interval?: BarInterval
  trading_mode?: TradingMode
  scenario_key: string
  blind_box_label: string
  reveal_title: string
  reveal_desc: string
  symbol: string | null
  stock_name: string | null
  start_date: string | null
  end_date: string | null
  start_equity: number
  end_equity: number
  strat_ret: number
  bench_ret: number
  win_rate: number
  trade_count: number
  max_dd: number
  payoff_ratio?: number | null
  expectancy_pct?: number | null
  profit_factor?: number | null
  total_fees?: number
  avg_mae_pct?: number | null
  avg_mfe_pct?: number | null
  stop_loss_hits?: number
  take_profit_hits?: number
  tag_stats?: Record<string, StatBucket>
  slot_stats?: Record<string, StatBucket>
}

export const INTERVAL_LABELS: Record<BarInterval, string> = {
  '1m': '1分',
  '5m': '5分',
  '15m': '15分',
  '30m': '30分',
  '60m': '60分',
  '1d': '日K',
}

export const TRADING_MODE_LABELS: Record<TradingMode, string> = {
  t1: 'A股 T+1',
  base_t: '底仓做T',
  t0: '自由 T+0',
}

export const SYMBOL_POOL_LABELS: Record<SymbolPool, string> = {
  market: '全市场',
  watchlist: '自选池',
  holdings: '持仓交割单',
}

export const SCENARIO_FILTER_LABELS: Record<ScenarioFilter, string> = {
  any: '全部随机',
  open_divergence: '早盘分歧',
  breakout_pullback: '突破回踩',
  sharp_drop_rebound: '急跌承接',
  late_surge: '尾盘异动',
}

export function intervalMinutes(interval: BarInterval): number {
  switch (interval) {
    case '1m':
      return 1
    case '5m':
      return 5
    case '15m':
      return 15
    case '30m':
      return 30
    case '60m':
      return 60
    default:
      return 1440
  }
}

const BASE = '/api/custom/kline-training'

export function useKlineTrainingStatus() {
  return useQuery({
    queryKey: QK.klineTrainingStatus,
    queryFn: ({ signal }) => request<KlineTrainingStatus>(`${BASE}/status`, { signal, quiet: true }),
    staleTime: 60_000,
    retry: false,
  })
}

export function useKlineTrainingSessions() {
  return useQuery({
    queryKey: QK.klineTrainingSessions,
    queryFn: ({ signal }) => request<TrainingSessionRecord[]>(`${BASE}/sessions`, { signal }),
    staleTime: 10_000,
  })
}

export function useCreateTrainingSession() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (input: CreateSessionInput) =>
      request<TrainingSessionRecord>(`${BASE}/sessions`, {
        method: 'POST',
        body: JSON.stringify(input),
      }),
    onSuccess: (created) => {
      client.setQueryData<TrainingSessionRecord[]>(QK.klineTrainingSessions, (old) =>
        old ? [created, ...old.filter((s) => s.id !== created.id)] : [created],
      )
      void client.invalidateQueries({ queryKey: QK.klineTrainingSessions })
    },
  })
}

export function useDeleteTrainingSession() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (sessionId: string) =>
      request<{ ok: boolean }>(`${BASE}/sessions/${encodeURIComponent(sessionId)}`, {
        method: 'DELETE',
      }),
    onSuccess: (_res, sessionId) => {
      client.setQueryData<TrainingSessionRecord[]>(QK.klineTrainingSessions, (old) =>
        old ? old.filter((s) => s.id !== sessionId) : old,
      )
      void client.invalidateQueries({ queryKey: QK.klineTrainingSessions })
    },
  })
}

export function useSaveTrainingRound() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ sessionId, round }: { sessionId: string; round: CreateRoundInput }) =>
      request<TrainingSessionRecord>(
        `${BASE}/sessions/${encodeURIComponent(sessionId)}/rounds`,
        {
          method: 'POST',
          body: JSON.stringify(round),
        },
      ),
    onSuccess: (updated) => {
      publishDesktopPetActivity('training.round_done')
      client.setQueryData<TrainingSessionRecord[]>(QK.klineTrainingSessions, (old) =>
        old ? old.map((s) => (s.id === updated.id ? updated : s)) : [updated],
      )
      void client.invalidateQueries({ queryKey: QK.klineTrainingSessions })
    },
  })
}

export function useExportTrainingToJournal() {
  return useMutation({
    mutationFn: ({ sessionId, ...body }: ExportJournalInput) =>
      request<ExportJournalResponse>(
        `${BASE}/sessions/${encodeURIComponent(sessionId)}/export-journal`,
        {
          method: 'POST',
          body: JSON.stringify(body),
        },
      ),
  })
}

export function drawBlindBox(params: {
  data_source: DataSourceMode
  bar_interval?: BarInterval
  symbol_pool?: SymbolPool
  scenario_filter?: ScenarioFilter
  exclude_keys: string[]
  scenario_idx?: number
}): Promise<BlindBoxPayload> {
  return request<BlindBoxPayload>(`${BASE}/blind-box`, {
    method: 'POST',
    quiet: true,
    body: JSON.stringify({
      ...params,
      bar_interval: params.bar_interval ?? '1d',
      symbol_pool: params.symbol_pool ?? 'market',
      scenario_filter: params.scenario_filter ?? 'any',
    }),
  })
}
