import { lazy, Suspense, useEffect, useMemo } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Loader2 } from 'lucide-react'
import { api, type MinuteKlineRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { klineMinuteQueryOptions, minuteRefetchInterval } from '@/lib/kline'
import type { DailySummary } from '@/lib/intraday-chart'
import type { ChartRenderer } from '@/lib/chart-types'
import { DataPreparationProgress } from '@/components/data/DataPreparationProgress'

const EChartsIntraday = lazy(() => import('./EChartsIntraday').then(m => ({ default: m.EChartsIntraday })))
const LightweightIntraday = lazy(() => import('./charts/LightweightIntraday').then(m => ({ default: m.LightweightIntraday })))
const CustomIntraday = lazy(() => import('./charts/CustomChart').then(m => ({ default: m.CustomIntraday })))

interface Props {
  alignedLayout?: boolean
  customIndicators?: boolean
  symbol: string
  renderer?: ChartRenderer
  date: string | null
  height?: number
  prevClose?: number
  dailySummary?: DailySummary
  className?: string
  onPriceHover?: (price: number | null) => void
  onPriceDoubleClick?: (price: number, currentPrice: number) => void
  currentPrice?: number
  priceLines?: { value: number; label?: string; color?: string }[]
  /** 自动刷新间隔(ms)。undefined/0 = 不轮询(默认)。个股对话框盘中实时刷新时传入。 */
  refetchIntervalMs?: number
}

export function StockIntradayChart({
  alignedLayout = false,
  symbol,
  renderer = 'echarts',
  customIndicators = false,
  date,
  height = 520,
  prevClose,
  dailySummary,
  className,
  onPriceHover,
  onPriceDoubleClick,
  currentPrice,
  priceLines,
  refetchIntervalMs,
}: Props) {
  const qc = useQueryClient()

  const minute = useQuery({
    // 轮询上下文 (个股详情) 传 live: 当日盘中后端直接实时拉取最新K,
    // 避免读到分钟增量落盘的上一轮本地分区; 历史日期后端自行忽略 live。
    ...klineMinuteQueryOptions(symbol, date ?? undefined, refetchIntervalMs != null),
    enabled: !!symbol && !!date,
    refetchInterval: minuteRefetchInterval(refetchIntervalMs),
  })

  const fetchMinute = useMutation({
    mutationFn: (target: { symbol: string; day: string }) => api.klineMinute(target.symbol, target.day, refetchIntervalMs != null, true),
    onMutate: target => qc.cancelQueries({ queryKey: QK.klineMinute(target.symbol, target.day), exact: true }),
    onSuccess: (result, target) => { qc.setQueryData(QK.klineMinute(target.symbol, target.day), result) },
  })
  const refetchSelectedDay = () => { if (date) fetchMinute.mutate({ symbol, day: date }) }

  const minuteRows: MinuteKlineRow[] = useMemo(() => minute.data?.rows ?? [], [minute.data?.rows])
  const customChart = renderer === 'lightweight' && customIndicators
  const Chart = customChart ? CustomIntraday : renderer === 'lightweight' ? LightweightIntraday : EChartsIntraday
  const isFiveMinute = minute.data?.frequency === '5m'
  const isPartial = minute.data?.source === 'local_partial'
  const chartHeight = renderer === 'lightweight' && !customChart && (isPartial || isFiveMinute) ? Math.max(260, height - 32) : height
  const chartNotice = isFiveMinute ? (
    <div className="px-1 py-1 text-[10px] text-muted">历史分时 · 5 分钟粒度{minute.data?.provider && ` · ${minute.data.provider}`}</div>
  ) : isPartial && minute.data ? (
    <div className={`${customChart ? '' : 'mb-1'} flex flex-wrap items-center gap-2 rounded border border-warning/30 bg-warning/5 px-2 py-1 text-[10px] text-warning`}>
      <span>该日分钟数据不完整：{minute.data.actual ?? minuteRows.length}/{minute.data.expected ?? 240} 根</span>
      <button type="button" onClick={refetchSelectedDay} disabled={fetchMinute.isPending}
        className="ml-auto shrink-0 rounded border border-warning/40 px-1.5 py-0.5 hover:bg-warning/10 disabled:opacity-50">
        {fetchMinute.isPending ? '补齐中…' : '尝试补齐'}
      </button>
    </div>
  ) : undefined

  useEffect(() => {
    onPriceHover?.(null)
  }, [date, onPriceHover])

  if (!symbol || !date) return null

  return (
    <div className={`${className ?? ''} ${alignedLayout ? 'stock-chart-stack' : ''}`} style={{ height: renderer === 'lightweight' && minuteRows.length > 0 ? undefined : height, minHeight: height, flexShrink: 0 }}>
      {minuteRows.length === 0 && <div className={alignedLayout ? 'stock-chart-full-state h-full' : 'h-full'}>
      {minute.isLoading && <div className="text-xs text-muted py-2">分时加载中…</div>}
      {!minute.isLoading && minuteRows.length === 0 && (
        <>
          {fetchMinute.isPending ? (
            <div className="flex items-center justify-center h-full gap-2 text-xs text-accent">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>正在获取分钟K数据…</span>
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center h-full gap-3 px-4">
              {minute.data?.preparation === 'loading' || minute.data?.preparation === 'retrying' ? (
                <DataPreparationProgress
                  compact
                  className="w-full max-w-sm"
                  status={minute.data.preparation}
                  label="正在后台准备该日分时"
                  retryingLabel="该日分时待补齐，后台会自动重试"
                  progress={minute.data.preparation_progress}
                />
              ) : (
                <div role="status" className="text-xs text-muted">
                  {minute.isError || fetchMinute.isError ? '该日分时获取失败' : `${date} 暂无分时数据`}
                </div>
              )}
              <button
                type="button" onClick={refetchSelectedDay}
                className="px-4 py-1.5 rounded-btn bg-elevated text-secondary text-xs font-medium hover:bg-elevated/80 transition-colors duration-150"
              >
                重新获取
              </button>
            </div>
          )}
        </>
      )}
      </div>}
      {minuteRows.length > 0 && (
        <div className={alignedLayout ? 'stock-chart-stack' : undefined}>
          {!customChart && chartNotice}
          <Suspense fallback={<div className="stock-chart-full-state text-xs text-muted py-4">正在加载图表…</div>}>
          <Chart
            alignedLayout={alignedLayout}
            {...(customChart ? { chartNotice } : {})}
            {...(renderer === 'lightweight' ? { intervalMinutes: isFiveMinute ? 5 as const : 1 as const } : {})}
            {...(customChart ? { indicatorRevision: minute.dataUpdatedAt } : {})}
            assetType={minute.data?.asset_type}
            symbol={symbol}
            data={minuteRows}
            height={chartHeight}
            prevClose={minute.data?.prev_close ?? prevClose}
            dailySummary={dailySummary}
            date={date}
            priceLimit={minute.data?.price_limit ?? undefined}
            onPriceHover={onPriceHover}
            onPriceDoubleClick={onPriceDoubleClick}
            currentPrice={currentPrice}
            priceLines={priceLines}
          />
          </Suspense>
        </div>
      )}
    </div>
  )
}
