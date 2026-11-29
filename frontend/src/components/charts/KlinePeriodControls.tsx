import { KLINE_PERIODS, type KlinePeriod } from '@/lib/kline-periods'

export function KlinePeriodControls({ value, onChange }: { value: KlinePeriod; onChange: (period: KlinePeriod) => void }) {
  return <div role="group" aria-label="K 线周期" className="inline-flex max-w-full flex-wrap items-center gap-0.5 rounded border border-border/60 bg-base/60 p-0.5">
    {KLINE_PERIODS.map(([period, label]) => <button type="button" key={period} aria-pressed={value === period}
      onClick={() => onChange(period)}
      className={`min-h-6 whitespace-nowrap rounded px-2 text-[11px] transition-colors focus-visible:ring-2 focus-visible:ring-accent/60 ${value === period ? 'bg-accent/20 font-medium text-accent' : 'text-secondary hover:bg-elevated hover:text-foreground'}`}>
      {label}
    </button>)}
  </div>
}
