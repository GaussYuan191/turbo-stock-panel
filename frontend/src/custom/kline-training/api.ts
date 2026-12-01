import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { publishDesktopPetActivity } from '@/lib/desktopPetEvents'

export type DataSourceMode = 'real' | 'simulated'

export interface IndicatorConfig {
  ma: boolean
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
  scenario_key: string
  blind_box_label: string
  warmup_end: number
  bars: TrainingBar[]
  reveal: BlindBoxReveal
}

export interface TrainingRoundRecord {
  round_num: number
  data_source: DataSourceMode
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
  default_normalize: boolean
  default_indicators: IndicatorConfig
  rounds: TrainingRoundRecord[]
}

export interface KlineTrainingStatus {
  real_stock_count: number
  min_bars_required: number
  simulated_count: number
}

export interface CreateSessionInput {
  title: string
  description: string
  planned_rounds: number
  initial_cash: number
  data_source: DataSourceMode
  default_normalize: boolean
  default_indicators: IndicatorConfig
}

export interface CreateRoundInput {
  round_num: number
  data_source: DataSourceMode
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

export function drawBlindBox(params: {
  data_source: DataSourceMode
  exclude_keys: string[]
  scenario_idx?: number
}): Promise<BlindBoxPayload> {
  return request<BlindBoxPayload>(`${BASE}/blind-box`, {
    method: 'POST',
    quiet: true,
    body: JSON.stringify(params),
  })
}
