import type { ReactNode } from 'react'
import { Link, useInRouterContext } from 'react-router-dom'
import { AlertCircle, ArrowRight } from 'lucide-react'

export interface RecoveryAction {
  label: string
  to?: string
  onClick?: () => void
  disabled?: boolean
  primary?: boolean
}

interface DataRecoveryHintProps {
  message: ReactNode
  hint?: ReactNode
  actions?: RecoveryAction[]
  compact?: boolean
  className?: string
}

function ActionItem({ action, inRouter }: { action: RecoveryAction; inRouter: boolean }) {
  const cls = action.primary
    ? 'inline-flex items-center gap-1 rounded-btn bg-accent px-2.5 py-1 text-xs font-medium text-white transition-colors hover:brightness-110 disabled:opacity-50'
    : 'inline-flex items-center gap-1 rounded-btn border border-border bg-surface px-2.5 py-1 text-xs font-medium text-secondary transition-colors hover:border-accent/40 hover:text-accent disabled:opacity-50'

  if (action.to) {
    if (inRouter) {
      return (
        <Link to={action.to} className={cls}>
          {action.label}
          <ArrowRight className="h-3 w-3" />
        </Link>
      )
    }
    return (
      <a href={action.to} className={cls}>
        {action.label}
        <ArrowRight className="h-3 w-3" />
      </a>
    )
  }

  return (
    <button
      type="button"
      onClick={action.onClick}
      disabled={action.disabled}
      className={cls}
    >
      {action.label}
    </button>
  )
}

/** 统一的数据缺失 / 不可用提示与可操作恢复入口 */
export function DataRecoveryHint({
  message,
  hint,
  actions = [],
  compact = false,
  className = '',
}: DataRecoveryHintProps) {
  const inRouter = useInRouterContext()

  if (compact) {
    return (
      <div className={`flex flex-wrap items-center gap-2 text-xs text-secondary ${className}`}>
        <span className="inline-flex items-center gap-1.5">
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-warning" />
          <span>{message}</span>
        </span>
        {hint && <span className="text-muted">{hint}</span>}
        {actions.map((action) => (
          <ActionItem key={action.label} action={action} inRouter={inRouter} />
        ))}
      </div>
    )
  }

  return (
    <div className={`rounded-card border border-border bg-surface/70 p-4 ${className}`}>
      <div className="flex items-start gap-2.5">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
        <div className="min-w-0 flex-1 space-y-2">
          <p className="text-sm text-foreground">{message}</p>
          {hint && <p className="text-xs leading-relaxed text-secondary">{hint}</p>}
          {actions.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              {actions.map((action) => (
                <ActionItem key={action.label} action={action} inRouter={inRouter} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
