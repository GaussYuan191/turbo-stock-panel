import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import { type DailyDataRevisions, type IntegrityAsset } from '@/lib/api'
import { useDailyIntegrity, useDataStatus } from '@/lib/useSharedQueries'
import { DAILY_DATA_QUERY_PREFIXES } from '@/lib/queryKeys'

const LABELS: Record<IntegrityAsset, string> = { stock: '股票', etf: 'ETF', index: '指数' }

export function DailyDataHealthNotice() {
  const { pathname } = useLocation()
  const health = useDailyIntegrity({ poll: true })
  const status = useDataStatus({ staleTime: 60_000, refetchInterval: q => q.state.data?.stats_pending ? 5_000 : false })
  const qc = useQueryClient()
  const previous = useRef<string | null>(null)
  const revisions = health.data?.data_revisions
  const version = revisions ? JSON.stringify(revisions) : null
  useEffect(() => {
    if (version === null) return
    if (version !== previous.current && (previous.current !== null || Object.values(revisions ?? {}).some(v => v !== '0'))) {
      // 后台自动修补/跨设备更新也要失效历史查询, 不依赖用户停留在数据页。
      void qc.invalidateQueries({ predicate: q => DAILY_DATA_QUERY_PREFIXES.has(String(q.queryKey[0])) })
    }
    previous.current = version
  }, [version, qc])
  const assets = health.data?.blocking_assets ?? []
  const data = status.data
  const pending = data?.stats_pending || data?.indicators_ready === false
  const prepProgress = data?.preparation_progress
  const daily = data?.daily?.latest_date
  const enriched = data?.enriched?.latest_date
  const behind = daily && enriched && enriched < daily
  const prepPct = prepProgress?.percent != null ? ` ${prepProgress.percent.toFixed(0)}%` : ''
  const prepStage = prepProgress?.stage ? `（${prepProgress.stage}${prepPct}）` : ''
  const problems = [
    assets.length > 0 && `${assets.map(a => LABELS[a]).join('、')}日K存在未完成的修补或重算，受影响的计算暂不可用。`,
    status.isError ? '数据统计获取失败' : pending ? `数据统计或指标更新中${prepStage}` : behind && '股票指标落后于日 K',
    health.isError && '日 K 健康状态获取失败',
  ].filter(Boolean)
  if (!problems.length) return null
  const unknown = '时间未知'
  const success = data?.last_pipeline_success ? new Date(data.last_pipeline_success) : null
  return (
    <div role="alert" className="mx-3 max-md:ml-16 mt-2 flex flex-col gap-1.5 rounded-btn border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <details className="min-w-0 flex-1">
          <summary className="cursor-pointer">{problems.join(' · ')} · 查看数据日期</summary>
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-secondary">
            <span>股票日 K {daily ?? unknown}</span>
            <span>股票指标 {enriched ?? unknown}</span>
            <span>分钟 K {data?.minute?.latest_date ?? unknown}</span>
            <span>财务 {data?.financials ? `${data.financials.rows.toLocaleString()} 条 · ` : ''}{unknown}</span>
            {assets.includes('etf') && <span>ETF 日 K {data?.etf_daily?.latest_date ?? unknown}</span>}
            {assets.includes('index') && <span>指数日 K {data?.index_daily?.latest_date ?? unknown}</span>}
            <span>最近盘后同步成功 {success && Number.isFinite(success.getTime())
              ? success.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : unknown}</span>
          </div>
        </details>
        {pathname !== '/data' && (
          <Link className="ml-auto shrink-0 underline underline-offset-2" to="/data">前往数据页处理</Link>
        )}
      </div>
      {pending && (
        <div
          className="h-1 w-full overflow-hidden rounded-full bg-warning/20"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={prepProgress?.percent != null ? Math.round(prepProgress.percent) : undefined}
        >
          <div
            className={`h-full rounded-full bg-warning transition-all duration-300 ${prepProgress?.percent == null ? 'w-2/5 animate-pulse' : ''}`}
            style={prepProgress?.percent != null ? { width: `${Math.min(100, Math.max(0, prepProgress.percent))}%` } : undefined}
          />
        </div>
      )}
    </div>
  )
}

export function DailyResultStaleNotice({ result, assetType = 'stock' }: { result: unknown; assetType?: IntegrityAsset }) {
  const health = useDailyIntegrity()
  if (result === null || typeof result !== 'object') return null
  const revisions = (result as { daily_data_revisions?: DailyDataRevisions }).daily_data_revisions
  const current = health.data?.data_revisions?.[assetType]
  if (!current || current === (revisions?.[assetType] ?? '0')) return null
  return (
    <div role="status" className="flex items-start gap-2 rounded-btn border border-warning/30 bg-warning/10 px-3 py-2 text-xs leading-relaxed text-warning">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>日K数据版本已变化，下方结果仍基于旧数据，请完成修补后重新运行验证。</span>
    </div>
  )
}
