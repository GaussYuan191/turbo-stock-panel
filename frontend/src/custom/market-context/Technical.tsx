import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { CandlestickChart } from 'lucide-react'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import type { DashboardWidgetContext } from '@/extensions/types'
import { KlinePeriodControls } from '@/components/charts/KlinePeriodControls'
import { LightweightDaily } from '@/components/charts/LightweightDaily'
import { api } from '@/lib/api'
import { indicatorBars, indicatorSourceIdentity, type ChartIndicatorDefinition } from '@/lib/custom-chart-indicators'
import { isMinutePeriod, usePeriodicKline, type KlinePeriod } from '@/lib/kline-periods'
import { useMarketReport } from './data'
import { formula, MAIN_INDICATORS, overlays, SUB_INDICATORS, type MainIndicator, type SubIndicator } from './indicators'
import { Empty, Widget } from './shared'
import { DataPreparationProgress } from '@/components/data/DataPreparationProgress'

const INSTRUMENTS = [
  ['000001.SH', '上证'], ['399001.SZ', '深证成指'], ['399006.SZ', '创业板'], ['000688.SH', '科创50'],
  ['000698.SH', '科创100'], ['000680.SH', '科创综指'], ['000016.SH', '上证50'], ['000300.SH', '沪深300'],
  ['000905.SH', '中证500'], ['000852.SH', '中证1000'], ['399303.SZ', '国证2000'], ['000985.SH', '全A'],
  ['399106.SZ', '深证综指'], ['399975.SZ', '证券'], ['513180.SH', '恒科ETF'], ['899050.BJ', '北证50'],
] as const
function Controls<T extends string | number>({ label, options, value, onSelect }: {
  label: string; options: readonly (readonly [T, string])[]; value: T; onSelect: (value: T) => void
}) {
  return <div role="group" aria-label={label} className="flex flex-wrap gap-0.5">
    {options.map(([id, text]) => <button key={id} type="button" aria-pressed={value === id}
      onClick={() => onSelect(id)}
      className={`rounded-md px-1.5 py-1 text-xs hover:bg-elevated ${value === id ? 'bg-accent/15 font-semibold text-accent' : 'text-secondary'}`}>
      {text}
    </button>)}
  </div>
}

export function Technical({ asOf }: DashboardWidgetContext) {
  const [symbol, setSymbol] = useState<typeof INSTRUMENTS[number][0]>('000001.SH')
  const [period, setPeriod] = useState<KlinePeriod>('daily')
  const [windowSize, setWindow] = useState(120)
  const [main, setMain] = useState<MainIndicator>('MA')
  const [sub, setSub] = useState<SubIndicator>('MACD')
  const minute = isMinutePeriod(period)
  const calendar = useMarketReport('technical', asOf, symbol, minute || period === 'daily' ? 'day' : period, !minute)
  const minutes = usePeriodicKline(symbol, minute ? period : '5m', asOf, undefined, minute)
  const query = minute ? minutes.query : calendar
  const rows = useMemo(() => minute ? minutes.query.data?.rows.map(row => ({
    ...row, datetime: row.date, date: row.date.slice(0, 16).replace('T', ' '),
  })) : calendar.data?.rows, [calendar.data?.rows, minute, minutes.query.data?.rows])
  const rowsKey = rows ? indicatorSourceIdentity(rows) : undefined
  const definitions = useMemo(() => [formula(main), formula(sub)].filter((value): value is ChartIndicatorDefinition => !!value), [main, sub])
  const computed = useQuery({
    queryKey: ['market-context', 'indicators', period, rowsKey, ...definitions.map(item => item.id)],
    queryFn: ({ signal }) => {
      const timeframe = minute ? 'minute' : 'daily'
      return api.evaluateChartIndicators({
        symbol, timeframe, rows: indicatorBars(rows ?? [], timeframe), definitions, supplied_period_bars: period !== 'daily',
      }, signal)
    },
    enabled: !!rows?.length && definitions.length > 0,
    staleTime: Infinity,
  })
  const extra = useMemo(() => {
    if (!rows?.length) return undefined
    const drawings = overlays(main, rows)
    if (!drawings.length) return computed.data
    return { times: computed.data?.times ?? rows.map(row => minute ? `${row.date}:00` : row.date), results: [...drawings, ...(computed.data?.results ?? [])],
      errors: computed.data?.errors ?? [], warnings: [], cache_hit: false, elapsed_ms: 0 }
  }, [main, rows, minute, computed.data])
  const name = INSTRUMENTS.find(([code]) => code === symbol)?.[1]
  return <Widget title="技术指标 · K 线" icon={CandlestickChart}
    hint={[name, rows?.at(-1)?.date, minute ? '' : calendar.data?.source].filter(Boolean).join(' · ')}
    busy={query.isFetching || (minute && minutes.refreshing) || computed.isFetching} refresh={() => {
      if (minute) minutes.refresh()
      else void calendar.refetch()
      if (computed.isError || computed.data?.errors.length) void computed.refetch()
    }}>
    <div className="space-y-1 border-b border-border pb-2">
      <Controls label="指数与 ETF" options={INSTRUMENTS} value={symbol} onSelect={setSymbol} />
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        <KlinePeriodControls value={period} onChange={setPeriod} />
        <Controls label="可见 K 线数量" options={[20, 60, 120, 250].map(n => [n, `N${n}`] as const)} value={windowSize} onSelect={setWindow} />
        <Controls label="主图指标" options={MAIN_INDICATORS.map(item => [item, item] as const)} value={main} onSelect={setMain} />
        <Controls label="副图指标" options={SUB_INDICATORS.map(item => [item, item] as const)} value={sub} onSelect={setSub} />
      </div>
    </div>
    {rows?.length ? <>
      <LightweightDaily data={rows} symbol={symbol} assetType={symbol === '513180.SH' ? 'etf' : 'index'} height={445} candlePeriod={period}
        showMA={main === 'MA'} activeIndicators={[
          ...(main === 'BOLL' ? ['boll'] : []),
          ...(['VOL', 'MACD', 'KDJ', 'RSI'].includes(sub) ? [sub.toLowerCase()] : []),
        ]} visibleBars={windowSize} customIndicatorValues={extra} volumeCompare={{ enabled: false, days: 1 }} />
      <p className="text-[11px] text-muted">
        {rows.length} 根 · {rows[0].date} 至 {rows.at(-1)?.date} · 拖动或滚动图表查看更多
        {main === '缠论' && ' · 包含处理、分型、笔和三笔重叠区'}
      </p>
      {computed.isFetching && <p className="text-[11px] text-muted">正在计算所选指标…</p>}
      {(computed.isError || !!computed.data?.errors.length) && <p role="status" className="text-xs text-muted">
        {computed.data?.errors.map(item => `${item.name}：${item.message}`).join(' · ') || '指标计算失败，请重试。'}
      </p>}
      {minute && (minutes.query.data?.preparation === 'loading' || minutes.query.data?.preparation === 'retrying') ? (
        <DataPreparationProgress
          compact
          status={minutes.query.data.preparation}
          label="正在后台准备分时行情"
          retryingLabel="部分分时行情待补齐，后台会自动重试"
          progress={minutes.query.data.preparation_progress}
        />
      ) : minute && (minutes.query.data?.partial || minutes.refreshFailed) && (
        <p role="status" className="text-xs text-muted">数据源暂不可用，显示已取得的行情。</p>
      )}
    </> : query.isFetching || (minute && minutes.refreshing) ? (
      <Empty>正在读取公开 K 线…</Empty>
    ) : (
      <DataRecoveryHint
        compact
        message={query.isError || (minute && minutes.refreshFailed) ? 'K 线读取失败，请点刷新重试。' : '所选日期暂无公开 K 线。'}
        actions={[
          { label: '前往数据同步', to: minute ? '/data?open=minute' : '/data?open=index' },
          { label: '数据源配置', to: '/settings?tab=data-sources' },
        ]}
      />
    )}
  </Widget>
}
