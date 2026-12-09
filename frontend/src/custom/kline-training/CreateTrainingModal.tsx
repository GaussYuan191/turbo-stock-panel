import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { cn } from '@/lib/cn'
import type { CreateSessionInput, DataSourceMode, IndicatorConfig, KlineTrainingStatus } from './api'

interface Props {
  open: boolean
  status: KlineTrainingStatus | undefined
  isSubmitting: boolean
  onClose: () => void
  onSubmit: (input: CreateSessionInput) => void
}

const DEFAULT_INDICATORS: IndicatorConfig = {
  ma: true,
  boll: false,
  vol: true,
  macd: true,
}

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

  // Always reset create form state when opening (never leak prior form inputs)
  useEffect(() => {
    if (!open) return
    setTitle('')
    setDescription('')
    setPlannedRounds(3)
    setInitialCash(100_000)
    setDataSource(hasReal ? 'real' : 'simulated')
    setIndicators({ ...DEFAULT_INDICATORS })
    setNormalize(true)
    setSelectedStrategyId('')
    setError('')
  }, [open, hasReal])

  const backdrop = useDialogBackdrop(onClose, () => !isSubmitting)

  if (!open) return null

  const strategies = strategiesQuery.data?.strategies ?? []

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
      setError('请先输入策略训练标题（例如：MA20 均线趋势 + MACD 零轴金叉验证）。')
      return
    }
    onSubmit({
      title: cleanTitle,
      description: description.trim(),
      planned_rounds: plannedRounds,
      initial_cash: initialCash,
      data_source: dataSource,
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
        className="flex w-full max-w-lg flex-col gap-4 rounded-dialog border border-border bg-surface p-5 shadow-2xl sm:p-6"
      >
        <div className="flex items-start justify-between border-b border-border pb-3">
          <div>
            <h3 className="text-[16px] font-semibold leading-6 text-foreground">新增策略模拟训练</h3>
            <p className="mt-0.5 text-xs text-secondary">
              定义本次想验证的交易策略与计划轮数，跨多段历史盲盒检验稳定性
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
          {strategies.length > 0 && (
            <div>
              <label htmlFor="kt-import-strategy" className="mb-1 block text-xs font-medium text-secondary">
                可选：从工作台策略带入名称与说明
              </label>
              <select
                id="kt-import-strategy"
                value={selectedStrategyId}
                onChange={(e) => handleImportStrategy(e.target.value)}
                className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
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
              placeholder="例如：MA20 均线趋势 + MACD 零轴金叉验证"
              className="w-full rounded-btn border border-border bg-base px-3 py-2 text-sm text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="kt-desc" className="mb-1 block text-xs font-medium text-foreground">
              策略简介与买卖纪律（盘中常驻提醒）
            </label>
            <textarea
              id="kt-desc"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="例如：仅在股价站上 MA20 且 MACD 金叉时分批建仓（先 20% 试仓，放量突破加 30%）；跌破 MA20 无条件清仓止损。"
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
                <div className="text-xs font-semibold">本地 A 股盲盒</div>
                <div className="mt-0.5 text-[11px] text-muted num">
                  {hasReal ? `可用标的 ${realCount.toLocaleString()} 只` : '暂无满足 140 根日K标的'}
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
                <div className="text-xs font-semibold">内置模拟样本</div>
                <div className="mt-0.5 text-[11px] text-muted num">
                  {status?.simulated_count ?? 6} 种典型走势模型
                </div>
              </button>
            </div>
            {dataSource === 'real' && !hasReal && (
              <p className="mt-1.5 text-[11px] text-warning">
                当前本地日K数据不足 140 根，开始前请先在「数据」页同步日K，或改选「内置模拟样本」。
                <Link to="/data?open=daily" onClick={onClose} className="ml-1.5 text-accent underline underline-offset-2">
                  前往数据页同步日 K
                </Link>
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="kt-rounds" className="mb-1 block text-xs font-medium text-foreground">
                计划验证轮数
              </label>
              <select
                id="kt-rounds"
                value={plannedRounds}
                onChange={(e) => setPlannedRounds(Number(e.target.value))}
                className="w-full rounded-btn border border-border bg-base px-3 py-2 text-sm text-foreground focus:border-accent focus:outline-none"
              >
                <option value={3}>3 轮（快速验证）</option>
                <option value={5}>5 轮（标准样本）</option>
                <option value={8}>8 轮（深度压力测试）</option>
              </select>
            </div>
            <div>
              <label htmlFor="kt-capital" className="mb-1 block text-xs font-medium text-foreground">
                初始资金（逐轮滚存）
              </label>
              <select
                id="kt-capital"
                value={initialCash}
                onChange={(e) => setInitialCash(Number(e.target.value))}
                className="w-full rounded-btn border border-border bg-base px-3 py-2 text-sm text-foreground num focus:border-accent focus:outline-none"
              >
                <option value={100_000}>¥100,000</option>
                <option value={500_000}>¥500,000</option>
                <option value={1_000_000}>¥1,000,000</option>
              </select>
            </div>
          </div>

          <div>
            <div className="mb-1.5 text-xs font-medium text-foreground">默认开启指标组合</div>
            <div className="flex flex-wrap gap-3 text-xs text-secondary">
              {(
                [
                  ['ma', 'MA 均线'],
                  ['boll', 'BOLL 布林带'],
                  ['vol', 'VOL 成交量'],
                  ['macd', 'MACD'],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="inline-flex cursor-pointer items-center gap-1.5 select-none">
                  <input
                    type="checkbox"
                    checked={indicators[key]}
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
