import { AlertTriangle, CheckCircle2, Loader2, RotateCcw, Square } from 'lucide-react'
import { cn } from '@/lib/cn'

export type AIProgressStatus = 'idle' | 'running' | 'success' | 'error' | 'stopped'

interface Props {
  status: AIProgressStatus
  progress: number
  stageLabel: string
  detail?: string
  elapsedSec?: number
  onStop?: () => void
  onRetry?: () => void
}

function fmtElapsed(sec: number | undefined): string {
  if (sec == null || !Number.isFinite(sec) || sec < 0) return '00:00'
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

const TONE_WRAP: Record<Exclude<AIProgressStatus, 'idle'>, string> = {
  running: 'border-accent/35 bg-accent/5',
  success: 'border-success/35 bg-success/5',
  error: 'border-danger/35 bg-danger/5',
  stopped: 'border-warning/35 bg-warning/5',
}

const TONE_TEXT: Record<Exclude<AIProgressStatus, 'idle'>, string> = {
  running: 'text-accent',
  success: 'text-success',
  error: 'text-danger',
  stopped: 'text-warning',
}

const TONE_BAR: Record<Exclude<AIProgressStatus, 'idle'>, string> = {
  running: 'bg-accent animate-pulse',
  success: 'bg-success',
  error: 'bg-danger',
  stopped: 'bg-warning',
}

export function AIProgressBanner({
  status,
  progress,
  stageLabel,
  detail,
  elapsedSec,
  onStop,
  onRetry,
}: Props) {
  if (status === 'idle') return null
  const clamped = Math.max(0, Math.min(100, Math.round(progress)))

  return (
    <div className={cn('rounded-card border p-3.5 transition-colors', TONE_WRAP[status])}>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className={cn('flex min-w-0 items-center gap-2 font-medium', TONE_TEXT[status])}>
          {status === 'running' && <Loader2 className="h-4 w-4 shrink-0 animate-spin" />}
          {status === 'success' && <CheckCircle2 className="h-4 w-4 shrink-0" />}
          {status === 'error' && <AlertTriangle className="h-4 w-4 shrink-0" />}
          {status === 'stopped' && <Square className="h-3.5 w-3.5 shrink-0" />}
          <span className="truncate">{stageLabel}</span>
        </div>

        <div className="flex shrink-0 items-center gap-2.5 whitespace-nowrap">
          {elapsedSec != null && (
            <span className="font-mono text-[11px] tabular-nums text-muted">
              用时 {fmtElapsed(elapsedSec)}
            </span>
          )}
          <span className={cn('font-mono text-[11px] font-semibold tabular-nums', TONE_TEXT[status])}>
            {clamped}%
          </span>
          {status === 'running' && onStop && (
            <button
              type="button"
              onClick={onStop}
              className="inline-flex items-center gap-1 rounded-btn border border-danger/40 bg-danger/10 px-2 py-0.5 text-[11px] font-medium text-danger transition-colors hover:bg-danger/20 whitespace-nowrap"
            >
              <Square className="h-2.5 w-2.5" /> 停止
            </button>
          )}
          {(status === 'error' || status === 'stopped') && onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-surface px-2 py-0.5 text-[11px] font-medium text-foreground transition-colors hover:bg-elevated whitespace-nowrap"
            >
              <RotateCcw className="h-3 w-3" /> 重试
            </button>
          )}
        </div>
      </div>

      <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-elevated">
        <div
          className={cn('h-full rounded-full transition-all duration-300 ease-out', TONE_BAR[status])}
          style={{ width: `${clamped}%` }}
        />
      </div>

      {detail && (
        <div className="mt-2 text-[11px] text-secondary leading-relaxed">
          {detail}
        </div>
      )}
    </div>
  )
}
