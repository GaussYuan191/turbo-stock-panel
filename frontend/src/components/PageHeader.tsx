import { cn } from '@/lib/cn'

interface Props {
  title: string
  subtitle?: React.ReactNode
  /** 标题右侧、subtitle 之前的额外节点(如状态徽标) */
  titleExtra?: React.ReactNode
  right?: React.ReactNode
  className?: string
}

export function PageHeader({ title, subtitle, titleExtra, right, className }: Props) {
  return (
    <header
      className={cn(
        'relative z-30 px-5 py-3 border-b border-border bg-surface/80 backdrop-blur-sm flex items-center justify-between gap-4 max-md:pl-16',
        className,
      )}
    >
      <div className="flex min-w-0 flex-col justify-center gap-0.5">
        <div className="flex items-center gap-2">
          <h1 className="shrink-0 whitespace-nowrap text-[18px] sm:text-xl font-semibold tracking-tight text-foreground">
            {title}
          </h1>
          {titleExtra}
        </div>
        {subtitle && (
          <span className="truncate whitespace-nowrap text-xs leading-tight text-secondary">{subtitle}</span>
        )}
      </div>
      {right}
    </header>
  )
}
