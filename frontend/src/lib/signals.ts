/**
 * 信号/字段显示名 — 展示侧统一查表。
 *
 * 日线信号布尔列 (csg_* 与迁移自内置、沿用 signal_* 列名的定义) 全部由
 * /api/custom-signals 的用户定义驱动, 中文名经 cnSignal 第二参数
 * (useCustomSignalNames 的列名→命名映射) 传入; 此处不再内置信号清单。
 * 信号 ID 语义与后端 backtest/strategy.py:_build_signal_mask 对齐。
 */

export type SignalKind = 'entry' | 'exit' | 'both'

export const MONITOR_INTRADAY_SIGNAL_LABELS: Record<string, string> = {
  signal_intraday_avg_cross_up: '分时价格上穿均价',
  signal_intraday_avg_cross_down: '分时价格下穿均价',
  signal_intraday_zero_cross_up: '分时价格上穿0轴',
  signal_intraday_zero_cross_down: '分时价格下穿0轴',
}

export const MONITOR_INTRADAY_SIGNAL_OPTIONS = Object.keys(MONITOR_INTRADAY_SIGNAL_LABELS)

/** 内置矩阵策略买卖信号 → 中文标签 */
export const MATRIX_BUILTIN_SIGNAL_LABELS: Record<string, string> = {
  signal_limit_up: '涨停',
  signal_limit_up_break: '断板转弱离场',
  signal_broken_board_recovery: '断板反包',
  signal_reversal_fail: '反转失败/破低离场',
  signal_near_limit_up: '逼近涨停(未封板)',
  signal_oversold_bounce: '超跌反弹',
  signal_oversold_reversal: '超跌反转',
  signal_oversold_exit: '超跌止盈/破位',
  signal_bullish_alignment: '均线多头排列',
  signal_pullback_ma20_bounce: '回踩MA20反弹',
  signal_pullback_to_support: '缩量回踩支撑',
  signal_strong_open: '强势高开',
  signal_active_limit_gene: '涨停基因活跃',
  signal_active_gene_cool: '股性冷却/破MA20',
  signal_boll_breakout_upper: '突破布林上轨',
  signal_boll_breakdown_lower: '跌破布林下轨',
  signal_breakout_high_60d: '放量创60日新高',
  signal_break_ma20_lose: '跌破MA20',
  signal_long_lower_shadow: '长下影反击',
  signal_ma5_lose_after_shadow: '长下影破位/超买',
  signal_ma_convergence_breakout: '均线粘合突破',
  signal_ma_golden_5_20: 'MA5上穿MA20',
  signal_ma_golden_20_60: 'MA20上穿MA60',
  signal_ma_dead_5_20: 'MA5下穿MA20',
  signal_macd_below_zero_revival: 'MACD零下回升',
  signal_macd_golden: 'MACD金叉',
  signal_macd_dead: 'MACD死叉',
  signal_n_day_low: '60日新低反转',
  signal_n_day_high: '60日新高突破',
  signal_platform_breakout: '平台整理突破',
  signal_platform_fail_ma20: '跌破MA20(平台失效)',
  signal_rsi_midline_pullback: 'RSI中轴回踩',
  signal_rsi_midline_fail: 'RSI破位/跌破MA20',
  signal_ma5_breakdown: '跌破MA5',
  signal_ma10_breakdown: '跌破MA10',
  signal_ma20_breakout: '突破MA20',
  signal_ma20_breakdown: '跌破MA20',
  signal_volume_surge: '放量拉升',
  signal_chanlun_buy1: '缠论一买(底背驰)',
  signal_chanlun_buy2: '缠论二买(不破前低)',
  signal_chanlun_buy3: '缠论三买(回踩中枢)',
  signal_chanlun_sell1: '缠论一卖(顶背驰)',
  signal_chanlun_sell2: '缠论二卖(不过前高)',
  signal_chanlun_sell3: '缠论三卖(反抽中枢)',
  signal_chanlun_top_break: '缠论破位(失守MA20/底分型)',
  signal_qw_box_breakout: '量化平台放量突破',
  signal_qw_active_pullback: '量化活跃缩量回踩',
  signal_qw_ma20_break: '跌破MA20止损离场',
  signal_qw_blowoff: '高位放量派发预警',
}

/** 盘中信号 → 中文标签 (日线信号标签由用户定义提供, 不在此表) */
export const SIGNAL_LABELS: Record<string, string> = { ...MONITOR_INTRADAY_SIGNAL_LABELS }

/** 常用技术指标/字段 → 中文 (阈值条件展示用, 与后端 ENRICHED_COLUMNS 对齐) */
const FIELD_LABELS: Record<string, string> = {
  close: '收盘价', open: '开盘价', high: '最高价', low: '最低价',
  change_pct: '涨跌幅', change_amount: '涨跌额', amplitude: '振幅',
  turnover_rate: '换手率', volume: '成交量', amount: '成交额',
  ma5: 'MA5', ma10: 'MA10', ma20: 'MA20', ma30: 'MA30', ma60: 'MA60',
  ema5: 'EMA5', ema10: 'EMA10', ema20: 'EMA20',
  macd_dif: 'MACD-DIF', macd_dea: 'MACD-DEA', macd_hist: 'MACD柱',
  boll_upper: '布林上轨', boll_lower: '布林下轨',
  kdj_k: 'KDJ-K', kdj_d: 'KDJ-D', kdj_j: 'KDJ-J',
  rsi_6: 'RSI6', rsi_14: 'RSI14', rsi_24: 'RSI24',
  vol_ratio_5d: '5日量比', vol_ratio_20d: '20日量比',
  vol_ma5: '5日均量', vol_ma10: '10日均量',
  high_60d: '60日最高', low_60d: '60日最低',
  momentum_5d: '5日动量', momentum_20d: '20日动量', momentum_60d: '60日动量',
  atr_14: 'ATR14', annual_vol_20d: '20日年化波动',
  consecutive_limit_ups: '连板数', consecutive_limit_downs: '跌停连板',
  limit_up_price: '涨停判定价', limit_down_price: '跌停判定价',
}

/**
 * 信号/字段 ID → 中文显示名。
 * 自定义信号列 (csg_/signal_*) 查传入的命名映射; 盘中信号查 SIGNAL_LABELS;
 * 技术指标查 FIELD_LABELS; 都找不到则原样返回。
 */
export function cnSignal(name: string, customNames?: Record<string, string>): string {
  if (customNames && name in customNames) return customNames[name]
  const known = SIGNAL_LABELS[name] ?? MATRIX_BUILTIN_SIGNAL_LABELS[name] ?? FIELD_LABELS[name]
  if (known) return known
  if (/^signal_(vq|dividend)[a-z0-9_]*_entry$/i.test(name)) return '截面轮动买入'
  if (/^signal_(vq|dividend)[a-z0-9_]*_exit$/i.test(name)) return '截面轮动调出'
  return name
}
