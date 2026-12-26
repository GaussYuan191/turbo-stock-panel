import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { cn } from '@/lib/cn'
import {
  SCENARIO_FILTER_LABELS,
  type BarInterval,
  type CreateSessionInput,
  type DataSourceMode,
  type IndicatorConfig,
  type KlineTrainingStatus,
  type ScenarioFilter,
  type SymbolPool,
  type TradingMode,
} from './api'

interface Props {
  open: boolean
  status: KlineTrainingStatus | undefined
  isSubmitting: boolean
  onClose: () => void
  onSubmit: (input: CreateSessionInput) => void
}

const DEFAULT_INDICATORS: IndicatorConfig = {
  ma: true,
  vwap: true,
  boll: false,
  vol: true,
  macd: true,
}

const INTERVAL_OPTIONS: Array<{ value: BarInterval; label: string; badge?: string }> = [
  { value: '1m', label: '1分' },
  { value: '5m', label: '5分', badge: '推荐' },
  { value: '15m', label: '15分' },
  { value: '30m', label: '30分' },
  { value: '60m', label: '60分' },
  { value: '1d', label: '日K' },
]

const TRADING_MODE_OPTIONS: Array<{ value: TradingMode; title: string; desc: string }> = [
  { value: 't1', title: 'A股标准 T+1', desc: '今买锁定次日卖 · 100股一手 · 涨跌停限制' },
  { value: 'base_t', title: '底仓做T', desc: '开局 50% 昨日底仓 · 专练正T/倒T降成本' },
  { value: 't0', title: '自由 T+0', desc: '日内随时买卖 · 保留手续费与止损风控' },
]

const STOP_LOSS_OPTIONS = [
  { value: 0, label: '关闭' },
  { value: 3, label: '3%' },
  { value: 5, label: '5% (默认)' },
  { value: 8, label: '8%' },
]

export function CreateTrainingModal({
  open,
  status,
  isSubmitting,
  onClose,
  onSubmit,
}: Props) {
  const realCount = status?.real_stock_count ?? 0
  const hasReal = realCount > 0

  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [plannedRounds, setPlannedRounds] = useState(3)
  const [initialCash, setInitialCash] = useState(100_000)
  const [barInterval, setBarInterval] = useState<BarInterval>('5m')
  const [tradingMode, setTradingMode] = useState<TradingMode>('t1')
  const [symbolPool, setSymbolPool] = useState<SymbolPool>('market')
  const [scenarioFilter, setScenarioFilter] = useState<ScenarioFilter>('any')
  const [defaultStopLossPct, setDefaultStopLossPct] = useState(5)
  const [dataSource, setDataSource] = useState<DataSourceMode>(hasReal ? 'real' : 'simulated')
  const [indicators, setIndicators] = useState<IndicatorConfig>(DEFAULT_INDICATORS)
  const [normalize, setNormalize] = useState(true)
  const [selectedStrategyId, setSelectedStrategyId] = useState('')
  const [error, setError] = useState('')

  const strategiesQuery = useQuery({
    queryKey: QK.strategyList('all', '1d', false),
    queryFn: () => api.strategyList(undefined, '1d', false),
    enabled: open,
    staleTime: 60_000,
    retry: false,
  })

  useEffect(() => {
    if (!open) return
    setTitle('')
    setDescription('')
    setPlannedRounds(3)
    setInitialCash(100_000)
    setBarInterval('5m')
    setTradingMode('t1')
    setSymbolPool('market')
    setScenarioFilter('any')
    setDefaultStopLossPct(5)
    setDataSource(hasReal || status?.minute_live_available ? 'real' : 'simulated')
    setIndicators({ ...DEFAULT_INDICATORS })
    setNormalize(true)
    setSelectedStrategyId('')
    setError('')
  }, [open, hasReal, status?.minute_live_available])

  const backdrop = useDialogBackdrop(onClose, () => !isSubmitting)

  if (!open) return null

  const strategies = strategiesQuery.data?.strategies ?? []
  const isMinute = barInterval !== '1d'

  const handleImportStrategy = (strategyId: string) => {
    setSelectedStrategyId(strategyId)
    if (!strategyId) return
    const target = strategies.find((s) => s.id === strategyId)
    if (!target) return
    setTitle(`${target.name} · 盲盒验证`)
    if (target.description?.trim()) {
      setDescription(target.description.trim())
    }
    setError('')
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const cleanTitle = title.trim()
    if (!cleanTitle) {
      setError('请先输入策略训练标题（例如：5m 回踩 VWAP 均价线低吸）。')
      return
    }
    onSubmit({
      title: cleanTitle,
      description: description.trim(),
      planned_rounds: plannedRounds,
      initial_cash: initialCash,
      data_source: dataSource,
      bar_interval: barInterval,
      trading_mode: tradingMode,
      symbol_pool: dataSource === 'real' ? symbolPool : 'market',
      scenario_filter: scenarioFilter,
      fee_rate: 0.00025,
      stamp_duty: 0.0005,
      slippage_bps: 5.0,
      default_stop_loss_pct: defaultStopLossPct,
      default_normalize: normalize,
      default_indicators: indicators,
    })
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3 backdrop-blur-[2px] sm:p-6"
      {...backdrop}
    >
      <form
        onSubmit={handleSubmit}
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[92vh] w-full max-w-xl flex-col gap-3.5 overflow-y-auto rounded-dialog border border-border bg-surface p-5 shadow-2xl sm:p-6"
      >
        <div className="flex items-start justify-between border-b border-border pb-3">
          <div>
            <h3 className="text-[16px] font-semibold leading-6 text-foreground">新增策略模拟训练</h3>
            <p className="mt-0.5 text-xs text-secondary">
              支持分钟级 / 日K 盲盒训练，实盘 T+1 规则、VWAP 均价线、止损支架与多周期日K对照
            </p>
          </div>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onClose}
            className="rounded-btn border border-border p-1 text-secondary transition-colors hover:bg-elevated hover:text-foreground"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex flex-col gap-3.5 text-xs sm:text-sm">
          {/* Interval selector */}
          <div>
            <div className="mb-1.5 flex items-center justify-between text-xs font-medium text-foreground">
              <span>训练 K 线周期</span>
              {isMinute && (
                <span className="text-[11px] font-normal text-secondary">
                  盘中可随时切大周期与日K背景（零未来函数）
                </span>
              )}
            </div>
            <div className="grid grid-cols-6 gap-1.5">
              {INTERVAL_OPTIONS.map((opt) => {
                const active = barInterval === opt.value
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setBarInterval(opt.value)}
                    className={cn(
                      'relative rounded-btn border px-2 py-1.5 text-center text-xs font-medium transition-colors',
                      active
                        ? 'border-accent bg-accent/15 font-semibold text-accent'
                        : 'border-border bg-base text-secondary hover:bg-elevated hover:text-foreground',
                    )}
                  >
                    <span>{opt.label}</span>
                    {opt.badge && (
                      <span className="ml-0.5 hidden text-[9px] opacity-80 sm:inline">·{opt.badge}</span>
                    )}
                  </button>
                )
              })}
            </div>
          </div>

          {/* Trading Mode */}
          <div>
            <div className="mb-1.5 text-xs font-medium text-foreground">交易规则模式</div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-3">
              {TRADING_MODE_OPTIONS.map((opt) => {
                const active = tradingMode === opt.value
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setTradingMode(opt.value)}
                    className={cn(
                      'rounded-btn border px-2.5 py-2 text-left transition-colors',
                      active
                        ? 'border-accent bg-accent/10 text-foreground'
                        : 'border-border bg-base text-secondary hover:bg-elevated',
                    )}
                  >
                    <div className="text-xs font-semibold">{opt.title}</div>
                    <div className="mt-0.5 text-[10px] leading-snug text-muted">{opt.desc}</div>
                  </button>
                )
              })}
            </div>
          </div>

          {strategies.length > 0 && (
            <div>
              <label htmlFor="kt-import-strategy" className="mb-1 block text-xs font-medium text-secondary">
                可选：从工作台策略带入名称与说明
              </label>
              <select
                id="kt-import-strategy"
                value={selectedStrategyId}
                onChange={(e) => handleImportStrategy(e.target.value)}
                className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-center text-xs text-foreground focus:border-accent focus:outline-none"
              >
                <option value="">-- 手动填写 --</option>
                {strategies.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label htmlFor="kt-title" className="mb-1 block text-xs font-medium text-foreground">
              策略训练标题 <span className="text-danger">*</span>
            </label>
            <input
              id="kt-title"
              type="text"
              autoFocus
              value={title}
              onChange={(e) => {
                setTitle(e.target.value)
                if (error) setError('')
              }}
              placeholder={isMinute ? '例如：5m 回踩 VWAP 均价线低吸 + 严格 5% 止损' : '例如：MA20 均线趋势 + MACD 零轴金叉验证'}
              className="w-full rounded-btn border border-border bg-base px-3 py-2 text-sm text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="kt-desc" className="mb-1 block text-xs font-medium text-foreground">
              策略简介与买卖纪律（盘中常驻提醒）
            </label>
            <textarea
              id="kt-desc"
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="例如：仅在日线趋势不空头且分钟线站上 VWAP 时试仓；跌破预设止损线无条件离场。"
              className="w-full rounded-btn border border-border bg-base px-3 py-2 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none sm:text-sm"
            />
          </div>

          <div>
            <div className="mb-1.5 block text-xs font-medium text-foreground">盲盒行情来源</div>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setDataSource('real')}
                className={cn(
                  'rounded-btn border px-3 py-2 text-left transition-colors',
                  dataSource === 'real'
                    ? 'border-accent bg-accent/10 text-foreground'
                    : 'border-border bg-base text-secondary hover:bg-elevated',
                )}
              >
                <div className="text-xs font-semibold">
                  {isMinute ? '真实 A 股分钟盲盒' : '本地 A 股盲盒'}
                </div>
                <div className="mt-0.5 text-[11px] text-muted num">
                  {isMinute
                    ? status?.minute_live_available || hasReal
                      ? `本地缓存 ${status?.minute_30m_count ?? 0} 个 30m 文件 · 公开源按需拉取`
                      : '需先同步日K作为标的池'
                    : hasReal
                      ? `可用标的 ${realCount.toLocaleString()} 只`
                      : '暂无满足 140 根日K标的'}
                </div>
              </button>
              <button
                type="button"
                onClick={() => setDataSource('simulated')}
                className={cn(
                  'rounded-btn border px-3 py-2 text-left transition-colors',
                  dataSource === 'simulated'
                    ? 'border-accent bg-accent/10 text-foreground'
                    : 'border-border bg-base text-secondary hover:bg-elevated',
                )}
              >
                <div className="text-xs font-semibold">
                  {isMinute ? '内置分钟模拟剧本' : '内置模拟样本'}
                </div>
                <div className="mt-0.5 text-[11px] text-muted num">
                  {isMinute
                    ? `${status?.minute_simulated_count ?? 6} 套日内微观结构剧本（0网络）`
                    : `${status?.simulated_count ?? 6} 种典型走势模型`}
                </div>
              </button>
            </div>
            {dataSource === 'real' && !hasReal && !isMinute && (
              <p className="mt-1.5 text-[11px] text-warning">
                当前本地日K数据不足 140 根，开始前请先在「数据」页同步日K，或改选「内置模拟样本」。
                <Link to="/data?open=daily" onClick={onClose} className="ml-1.5 text-accent underline underline-offset-2">
                  前往数据页同步日 K
                </Link>
              </p>
            )}
          </div>

          {/* Targeted Symbol Pool (Phase C) */}
          {dataSource === 'real' && (
            <div>
              <div className="mb-1.5 text-xs font-medium text-foreground">抽题标的池</div>
              <div className="grid grid-cols-3 gap-1.5">
                {(
                  [
                    ['market', '全市场 A 股', `${realCount.toLocaleString()} 只`],
                    ['watchlist', '我的自选股', `${status?.watchlist_count ?? 0} 只`],
                    ['holdings', '持仓 & 交割单', `${status?.holdings_count ?? 0} 只`],
                  ] as const
                ).map(([val, label, sub]) => {
                  const active = symbolPool === val
                  return (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setSymbolPool(val)}
                      className={cn(
                        'rounded-btn border px-2 py-1.5 text-left transition-colors',
                        active
                          ? 'border-accent bg-accent/10 text-foreground'
                          : 'border-border bg-base text-secondary hover:bg-elevated',
                      )}
                    >
                      <div className="text-xs font-semibold">{label}</div>
                      <div className="mt-0.5 text-[10px] text-muted num">{sub}</div>
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {/* Scenario Drill Filter (Phase C) */}
          <div>
            <div className="mb-1.5 text-xs font-medium text-foreground">专项形态场景</div>
            <div className="flex flex-wrap gap-1.5">
              {(Object.entries(SCENARIO_FILTER_LABELS) as Array<[ScenarioFilter, string]>).map(
                ([val, label]) => {
                  const active = scenarioFilter === val
                  return (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setScenarioFilter(val)}
                      className={cn(
                        'rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
                        active
                          ? 'border-accent bg-accent/15 font-semibold text-accent'
                          : 'border-border bg-base text-secondary hover:bg-elevated hover:text-foreground',
                      )}
                    >
                      {label}
                    </button>
                  )
                },
              )}
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5">
            <div>
              <label htmlFor="kt-rounds" className="mb-1 block text-xs font-medium text-foreground">
                计划轮数
              </label>
              <select
                id="kt-rounds"
                value={plannedRounds}
                onChange={(e) => setPlannedRounds(Number(e.target.value))}
                className="w-full rounded-btn border border-border bg-base px-2 py-2 text-center text-xs text-foreground focus:border-accent focus:outline-none sm:text-sm"
              >
                <option value={3}>3 轮（快速）</option>
                <option value={5}>5 轮（标准）</option>
                <option value={8}>8 轮（深度）</option>
              </select>
            </div>
            <div>
              <label htmlFor="kt-capital" className="mb-1 block text-xs font-medium text-foreground">
                初始资金
              </label>
              <select
                id="kt-capital"
                value={initialCash}
                onChange={(e) => setInitialCash(Number(e.target.value))}
                className="w-full rounded-btn border border-border bg-base px-2 py-2 text-center text-xs text-foreground num focus:border-accent focus:outline-none sm:text-sm"
              >
                <option value={100_000}>¥100,000</option>
                <option value={500_000}>¥500,000</option>
                <option value={1_000_000}>¥1,000,000</option>
              </select>
            </div>
            <div>
              <label htmlFor="kt-sl" className="mb-1 block text-xs font-medium text-foreground">
                默认止损线
              </label>
              <select
                id="kt-sl"
                value={defaultStopLossPct}
                onChange={(e) => setDefaultStopLossPct(Number(e.target.value))}
                className="w-full rounded-btn border border-border bg-base px-2 py-2 text-center text-xs text-foreground num focus:border-accent focus:outline-none sm:text-sm"
              >
                {STOP_LOSS_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="rounded-btn border border-border/70 bg-elevated/40 px-3 py-1.5 text-[11px] text-secondary">
            实盘摩擦默认：佣金万 2.5（最低 ¥5）· 卖出印花税万 5 · 滑点 0.05%（按成交额计入盈亏）
          </div>

          <div>
            <div className="mb-1.5 text-xs font-medium text-foreground">默认开启指标组合</div>
            <div className="flex flex-wrap gap-3 text-xs text-secondary">
              {(
                [
                  ['ma', 'MA 均线'],
                  ['vwap', 'VWAP 均价线'],
                  ['boll', 'BOLL 布林带'],
                  ['vol', 'VOL 成交量'],
                  ['macd', 'MACD'],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="inline-flex cursor-pointer items-center gap-1.5 select-none">
                  <input
                    type="checkbox"
                    checked={Boolean(indicators[key])}
                    onChange={(e) =>
                      setIndicators((prev) => ({ ...prev, [key]: e.target.checked }))
                    }
                    className="rounded border-border text-accent focus:ring-accent"
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          </div>

          <label className="inline-flex cursor-pointer items-center gap-2 pt-0.5 text-xs text-secondary select-none">
            <input
              type="checkbox"
              checked={normalize}
              onChange={(e) => setNormalize(e.target.checked)}
              className="rounded border-border text-accent focus:ring-accent"
            />
            <span>默认开启价格归一化（初始价折算为 100，消除标的价格记忆干扰）</span>
          </label>

          {error && (
            <div className="rounded-btn border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
              {error}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-border pt-3">
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onClose}
            className="rounded-btn border border-border bg-base px-4 py-2 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground sm:text-sm"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={isSubmitting}
            className="rounded-btn bg-accent px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent/90 disabled:opacity-50 sm:text-sm"
          >
            {isSubmitting ? '正在创建...' : '创建并开始第 1 轮'}
          </button>
        </div>
      </form>
    </div>
  )
}
