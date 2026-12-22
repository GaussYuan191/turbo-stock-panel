import { Loader2, RefreshCw } from 'lucide-react'
import type { DataPreparationProgressInfo, DataPreparationStatus } from '@/lib/api'
import { cn } from '@/lib/cn'

interface DataPreparationProgressProps {
  status?: DataPreparationStatus | null
  label: string
  retryingLabel?: string
  progress?: DataPreparationProgressInfo | null
  compact?: boolean
  className?: string
}

export function DataPreparationProgress({
  status = 'loading',
  label,
  retryingLabel,
  progress,
  compact = false,
  className,
}: DataPreparationProgressProps) {
  const isRetrying = status === 'retrying'
  const total = progress?.total ?? 0
  const done = Math.min(total > 0 ? total : progress?.done ?? 0, Math.max(0, progress?.done ?? 0))
  const percent =
    progress?.percent != null && Number.isFinite(progress.percent)
      ? Math.min(100, Math.max(0, progress.percent))
      : total > 0
        ? Math.min(100, Math.max(0, (done / total) * 100))
        : null
  const failed = progress?.failed ?? 0
  const stage = progress?.stage?.trim() || ''
  const current = progress?.current?.trim() || ''
  const title = isRetrying ? (retryingLabel ?? label) : label
  const determinate = percent !== null

  const bar = (
    <div
      className={cn(
        'w-full overflow-hidden rounded-full bg-elevated',
        compact ? 'h-1' : 'h-1.5',
      )}
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={determinate ? Math.round(percent) : undefined}
    >
      <div
        className={cn(
          'h-full rounded-full transition-all duration-300 ease-out',
          isRetrying ? 'bg-warning' : 'bg-accent',
          !determinate && 'w-2/5 animate-pulse',
        )}
        style={determinate ? { width: `${percent}%` } : undefined}
      />
    </div>
  )

  if (compact) {
    return (
      <div
        role="status"
        aria-live="polite"
        className={cn(
          'flex min-w-0 flex-col gap-1 rounded-btn border px-2.5 py-1.5 text-[11px]',
          isRetrying
            ? 'border-warning/30 bg-warning/10 text-warning'
            : 'border-accent/25 bg-accent/5 text-secondary',
          className,
        )}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          {isRetrying ? (
            <RefreshCw className="h-3 w-3 shrink-0" />
          ) : (
            <Loader2 className="h-3 w-3 shrink-0 animate-spin text-accent" />
          )}
          <span className="truncate font-medium text-foreground">{title}</span>
          {stage && stage !== title && (
            <span className="truncate text-muted">{stage}</span>
          )}
          {current && (
            <span className="hidden shrink-0 font-mono text-[10px] text-muted sm:inline">
              {current}
            </span>
          )}
          <span className="ml-auto flex shrink-0 items-center gap-1.5 font-mono tabular-nums">
            {total > 0 && (
              <span className="text-muted">
                {done}/{total}
              </span>
            )}
            {failed > 0 && (
              <span className="text-warning">待重试 {failed}</span>
            )}
            {determinate && (
              <span className={cn('font-semibold', isRetrying ? 'text-warning' : 'text-accent')}>
                {percent.toFixed(0)}%
              </span>
            )}
          </span>
        </div>
        {bar}
      </div>
    )
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'flex flex-col gap-2 rounded-btn border px-3 py-2.5 text-xs',
        isRetrying
          ? 'border-warning/35 bg-warning/10 text-warning'
          : 'border-accent/30 bg-accent/5 text-secondary',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        {isRetrying ? (
          <RefreshCw className="h-3.5 w-3.5 shrink-0" />
        ) : (
          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" />
        )}
        <span className="font-medium text-foreground">{title}</span>
        {stage && stage !== title && (
          <span className="truncate text-muted">· {stage}</span>
        )}
        {current && (
          <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-secondary">
            {current}
          </span>
        )}
        <span className="ml-auto flex shrink-0 items-center gap-2 font-mono tabular-nums">
          {total > 0 && (
            <span className="text-muted">
              {done}/{total}
            </span>
          )}
          {failed > 0 && (
            <span className="text-warning">待重试 {failed}</span>
          )}
          <span className={cn('font-semibold', isRetrying ? 'text-warning' : 'text-accent')}>
            {determinate ? `${percent.toFixed(0)}%` : '准备中'}
          </span>
        </span>
      </div>
      {bar}
    </div>
  )
}
