import { request } from '@/lib/api'

export interface HistBin {
  x0: number
  x1: number
  count: number
}

export interface QuantileStats {
  mean: number | null
  std: number | null
  min: number | null
  p5: number | null
  p25: number | null
  p50: number | null
  p75: number | null
  p95: number | null
  max: number | null
}

export interface LabStrategyItem {
  id: string
  name: string
  description: string
  source: string
  execution_backend: string
  asset_types: string[]
  tags: string[]
  regime_label?: string | null
  archived?: boolean
  ledger: {
    total_runs: number
    distinct_configs: number
    effective_trials: number
    latest_ts: number | null
    latest_sharpe: number | null
    latest_source: string | null
  } | null
  last_report: {
    run_id: string
    ts: number
    score: number | null
    status: 'passed' | 'watch' | 'high_risk' | 'insufficient' | null
    start: string | null
    end: string | null
    holdout_mode?: string | null
    market_regime?: 'bull' | 'bear' | 'range' | null
  } | null
}

export interface CompactBacktestStats {
  total_return: number | null
  annual_return: number | null
  max_drawdown: number | null
  sharpe: number | null
  sortino: number | null
  win_rate: number | null
  profit_factor: number | null
  n_trades: number
  trading_days: number
  final_equity: number | null
  excess_return?: number | null
  info_ratio?: number | null
  ir_dsr?: number | null
}

export interface MarketContextInfo {
  benchmark_note?: string
  prior_regimes?: { lookback: number; threshold: number; rows: {regime: string; days: number; mean_daily_excess: number | null}[] }

  benchmark_total_return: number
  benchmark_annual_return: number
  benchmark_sharpe: number
  benchmark_max_drawdown: number
  regime: 'bull' | 'bear' | 'range'
  bars: number
  years_approx: number
  is_short_sample: boolean
  sample_warning: string | null
}

export interface HoldoutVaultRunInfo {
  vault_enabled: boolean
  mode_requested: 'respect_vault' | 'evaluate_holdout'
  mode_applied: 'respect_vault' | 'evaluate_holdout' | 'none'
  cutoff_date: string | null
  requested_start: string
  requested_end: string
  effective_start: string
  effective_end: string
  clamped: boolean
  evaluated: boolean
  purge_bars: number
  warning: string | null
}

export interface TemporalOosWindow extends CompactBacktestStats {
  start: string
  end: string
  bars: number
  benchmark_return: number
  placebo_p?: number | null
}

export interface TemporalOosInfo {
  status: 'ok' | 'skipped'
  split_type: 'holdout_vault' | 'auto_70_30' | 'insufficient'
  purge_bars: number
  is_window: TemporalOosWindow | null
  oos_window: TemporalOosWindow | null
  sharpe_retention: number | null
  oos_placebo_p: number | null
  folds: Array<{
    fold: number
    start: string
    end: string
    bars: number
    total_return: number | null
    sharpe: number | null
    max_drawdown: number | null
    n_trades: number
    benchmark_return: number
    excess_return: number | null
    beat_benchmark: boolean
  }>
  fold_positive_ratio: number | null
  fold_beat_benchmark_ratio: number | null
}

export interface CscvInfo {
  status: string
  reason?: string
  pbo: number | null
  prob_oos_loss?: number | null
  median_logit?: number | null
  mean_oos_rank_pct?: number | null
  n_segments?: number
  n_candidates?: number
  n_splits?: number
  risk_level?: 'low' | 'medium' | 'high'
  logit_histogram?: Array<{
    bin_start: number
    bin_end: number
    count: number
    is_overfit: boolean
  }>
}

export interface ParamRobustnessInfo {
  status: 'ok' | 'skipped'
  reason?: string
  n_neighbors?: number
  baseline_sharpe?: number | null
  median_neighbor_sharpe?: number | null
  sharpe_retention?: number | null
  plateau_survival_ratio?: number | null
  cscv?: CscvInfo
  neighbors?: Array<{
    label: string
    params: Record<string, any>
    total_return: number | null
    sharpe: number | null
    max_drawdown: number | null
    n_trades: number
  }>
}

export interface OverfitCheckItem {
  id: string
  label: string
  status: 'pass' | 'warn' | 'fail' | 'skip'
  metric: string
  threshold: string
  detail: string
}

export interface DsrInfo {
  sharpe: number | null
  n_obs: number | null
  n_trials: number
  sharpe_variance: number
  variance_source: string
  expected_max_sharpe: number
  dsr_probability: number | null
  risk_level: 'low' | 'medium' | 'high' | 'insufficient'
}

export interface LedgerSummary {
  strategy_id: string
  total_runs: number
  distinct_configs: number
  effective_trials: number
  latest_ts: number | null
  latest_sharpe: number | null
  dsr: DsrInfo
  recent_entries: Array<{
    ts: number
    source: string
    config_sig: string
    n_trials_added: number
    sharpe: number | null
    total_return: number | null
    max_drawdown: number | null
    n_trades: number | null
    entry_fill: string | null
    exit_fill: string | null
    start: string | null
    end: string | null
  }>
}

export interface OverfitLabReport {
  run_id: string
  ts: number
  strategy_id: string
  strategy_name: string
  strategy_source: string
  execution_backend: string
  config: Record<string, any>
  matrix_shape: { bars: number; symbols: number }
  market_context?: MarketContextInfo
  holdout_vault?: HoldoutVaultRunInfo
  baselines: {
    close_t: CompactBacktestStats | null
    open_t1: CompactBacktestStats
    open_high_slip: CompactBacktestStats
    high_slip_bps: number
    fill_sharpe_decay_pct: number | null
    fill_return_decay_pct: number | null
    slippage_sharpe_decay_pct: number | null
  }
  temporal_oos?: TemporalOosInfo
  param_robustness?: ParamRobustnessInfo
  random_windows: {
    n_trials: number
    positive_ratio: number | null
    beat_benchmark_ratio?: number | null
    sharpe_positive_ratio: number | null
    return_quantiles: QuantileStats
    excess_return_quantiles?: QuantileStats
    sharpe_quantiles: QuantileStats
    drawdown_quantiles: QuantileStats
    return_histogram: HistBin[]
    excess_histogram?: HistBin[]
    samples: Array<{
      start: string
      end: string
      bars: number
      benchmark_return?: number | null
      excess_return?: number | null
      total_return: number | null
      sharpe: number | null
      max_drawdown: number | null
      n_trades: number
    }>
  }
  random_universes: {
    n_trials: number
    universe_size: number
    subsample_ratio: number
    positive_ratio: number | null
    beat_benchmark_ratio?: number | null
    return_quantiles: QuantileStats
    excess_return_quantiles?: QuantileStats
    sharpe_quantiles: QuantileStats
    return_cv: number | null
    return_histogram: HistBin[]
  }
  random_placebo: {
    n_trials: number
    real_sharpe: number | null
    real_return: number | null
    p_value_sharpe: number | null
    p_value_return: number | null
    z_score_sharpe: number | null
    sharpe_quantiles: QuantileStats
    return_quantiles: QuantileStats
    sharpe_histogram: HistBin[]
  }
  synthetic_random_markets: {
    status: 'ok' | 'skipped'
    reason?: string
    n_trials?: number
    n_ok?: number
    crash_count?: number
    positive_ratio?: number | null
    mean_return?: number | null
    median_return?: number | null
    mean_sharpe?: number | null
    mean_trades?: number | null
    leak_suspect?: boolean
    return_histogram?: HistBin[]
  }
  concentration: {
    total_pnl: number
    n_trades: number
    pnl_ex_top3_trades: number
    pnl_ex_top5pct_trades: number
    pnl_ex_top3_symbols: number
    top3_trades_share: number | null
    top3_symbols_share: number | null
    top3_symbols: Array<{ symbol: string; name: string; pnl: number; n_trades: number }>
    best_month: string | null
    best_month_return: number | null
    yearly_breakdown: Array<{
      year: string
      total_return: number | null
      sharpe: number | null
      max_drawdown: number | null
      n_trades: number
    }>
  }
  universe_and_basis_audit?: {
    pit_universe: {
      st_mask_mode: 'pit_interval' | 'static_fallback'
      st_evidence_scope?: string
      st_evidence_note?: string
      st_interval_symbols?: number
      st_history_rows: number
      st_history_symbols: number
      st_imported_rows: number
      delisted_count: number
      dynamic_available: boolean
      recommended_research_basis: 'dynamic' | 'hfq'
      basis_reason: string
    }
    primary_basis: string
    compare_basis: string
    compare_status: string
    qfq_vs_hfq_sharpe_diff: number | null
    qfq_vs_hfq_return_diff: number | null
    compare_stats: CompactBacktestStats | null
    warning: string | null
  }
  orthogonality?: OrthogonalityInfo
  dsr_ledger: LedgerSummary
  verdict: {
    score: number | null
    base_score?: number
    status: 'passed' | 'watch' | 'high_risk' | 'insufficient'
    summary: string
    checks: OverfitCheckItem[]
    penalties?: Array<{ reason: string; points: number }>
  }
  elapsed_ms: number
}

export interface OrthogonalityPeerItem {
  strategy_id: string
  strategy_name: string
  common_days: number
  pearson_corr: number | null
  active_corr: number | null
  beta: number | null
  r_squared: number | null
  alpha_annual: number | null
  alpha_tstat: number | null
  residual_sharpe: number | null
  symbol_jaccard: number | null
}

export interface OrthogonalityInfo {
  status: 'ok' | 'skipped'
  verdict: 'orthogonal' | 'moderate_overlap' | 'redundant' | 'insufficient'
  reason?: string
  peers_evaluated: number
  max_corr?: number | null
  most_similar_strategy_id?: string | null
  most_similar_strategy_name?: string | null
  max_active_corr?: number | null
  max_symbol_jaccard?: number | null
  pool_r_squared?: number | null
  pool_residual_alpha_annual?: number | null
  pool_residual_sharpe?: number | null
  pool_alpha_tstat?: number | null
  peers: OrthogonalityPeerItem[]
  warnings: string[]
}

export interface OverfitRunParams {
  strategy_id: string
  start: string
  end: string
  asset_type: 'stock' | 'etf'
  max_positions: number
  initial_capital: number
  commission_pct: number
  stamp_tax_pct: number
  slippage_bps: number
  price_basis: 'qfq' | 'hfq'
  n_random_windows: number
  n_random_universes: number
  universe_subsample_ratio: number
  n_placebo_trials: number
  n_synthetic_markets: number
  synthetic_stocks: number
  synthetic_bars: number
  holdout_mode: 'respect_vault' | 'evaluate_holdout'
  enable_param_perturbation: boolean
  purge_bars: number
  seed: number
}

export const overfitLabApi = {
  strategies: () =>
    request<{ items: LabStrategyItem[] }>('/api/custom/overfit-lab/strategies'),
  latestReport: (strategyId: string) =>
    request<OverfitLabReport>(`/api/custom/overfit-lab/reports/${encodeURIComponent(strategyId)}`),
  ledger: (strategyId?: string) =>
    strategyId
      ? request<LedgerSummary>(`/api/custom/overfit-lab/ledger?strategy_id=${encodeURIComponent(strategyId)}`)
      : request<{ items: Array<{ strategy_id: string; total_runs: number; effective_trials: number }> }>('/api/custom/overfit-lab/ledger'),
  clearLedger: (strategyId: string) =>
    request<{ ok: boolean; deleted: number }>(`/api/custom/overfit-lab/ledger/${encodeURIComponent(strategyId)}`, {
      method: 'DELETE',
    }),
  cancel: (requestId: string) =>
    request<{ ok: boolean }>('/api/custom/overfit-lab/cancel', {
      method: 'POST',
      body: JSON.stringify({ request_id: requestId }),
    }),
}

export function openOverfitLabStream(
  params: OverfitRunParams,
  requestId: string,
  handlers: {
    onProgress: (p: { phase: string; stage: string; percent: number }) => void
    onDone: (report: OverfitLabReport) => void
    onError: (message: string) => void
  },
): EventSource {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    sp.set(k, String(v))
  }
  sp.set('request_id', requestId)
  const es = new EventSource(`/api/custom/overfit-lab/stream?${sp.toString()}`)
  es.addEventListener('progress', (e: MessageEvent) => {
    try {
      handlers.onProgress(JSON.parse(e.data))
    } catch { /* ignore */ }
  })
  es.addEventListener('done', (e: MessageEvent) => {
    try {
      handlers.onDone(JSON.parse(e.data))
    } catch {
      handlers.onError('验证报告解析失败')
    }
    es.close()
  })
  es.addEventListener('error', (e: MessageEvent) => {
    let msg = '连接中断，请重试'
    if (e.data) {
      try {
        msg = JSON.parse(e.data)?.message ?? msg
      } catch { /* ignore */ }
    }
    handlers.onError(msg)
    es.close()
  })
  return es
}
