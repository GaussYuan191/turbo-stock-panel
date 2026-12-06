import { useMemo, useState } from 'react'

// Deterministic 26-bar OHLC series depicting pullback + squeeze + upward breakout + pullback
const SAMPLE_OHLC = [
  { o: 10.8, h: 10.95, l: 10.55, c: 10.65 },
  { o: 10.65, h: 10.72, l: 10.35, c: 10.42 },
  { o: 10.42, h: 10.5, l: 10.12, c: 10.18 },
  { o: 10.18, h: 10.32, l: 9.95, c: 10.25 },
  { o: 10.25, h: 10.48, l: 10.15, c: 10.4 },
  { o: 10.4, h: 10.55, l: 10.28, c: 10.38 },
  { o: 10.38, h: 10.45, l: 10.2, c: 10.32 },
  { o: 10.32, h: 10.46, l: 10.24, c: 10.42 },
  { o: 10.42, h: 10.52, l: 10.34, c: 10.48 },
  { o: 10.48, h: 10.56, l: 10.39, c: 10.5 },
  { o: 10.5, h: 10.59, l: 10.42, c: 10.54 },
  { o: 10.54, h: 10.95, l: 10.52, c: 10.9 },
  { o: 10.9, h: 11.38, l: 10.85, c: 11.32 },
  { o: 11.32, h: 11.75, l: 11.22, c: 11.68 },
  { o: 11.68, h: 11.88, l: 11.45, c: 11.52 },
  { o: 11.52, h: 11.65, l: 11.3, c: 11.4 },
  { o: 11.4, h: 11.85, l: 11.36, c: 11.8 },
  { o: 11.8, h: 12.25, l: 11.72, c: 12.18 },
  { o: 12.18, h: 12.68, l: 12.12, c: 12.6 },
  { o: 12.6, h: 12.95, l: 12.42, c: 12.78 },
  { o: 12.78, h: 12.88, l: 12.35, c: 12.44 },
  { o: 12.44, h: 12.55, l: 12.1, c: 12.18 },
  { o: 12.18, h: 12.3, l: 11.88, c: 11.95 },
  { o: 11.95, h: 12.22, l: 11.86, c: 12.14 },
  { o: 12.14, h: 12.48, l: 12.08, c: 12.42 },
  { o: 12.42, h: 12.75, l: 12.35, c: 12.68 },
] as const

function computeSma(values: readonly number[], period: number): Array<number | null> {
  return values.map((_, idx) => {
    if (idx < period - 1) return null
    let sum = 0
    for (let j = idx - period + 1; j <= idx; j++) sum += values[j]
    return sum / period
  })
}

export function InteractiveMaDiagram() {
  const [shortN, setShortN] = useState(5)
  const [longN, setLongN] = useState(14)

  const { maShort, maLong, goldenCount, deathCount } = useMemo(() => {
    const closes = SAMPLE_OHLC.map(b => b.c)
    const s = computeSma(closes, shortN)
    const l = computeSma(closes, longN)
    let g = 0
    let d = 0
    for (let i = 1; i < closes.length; i++) {
      if (s[i - 1] != null && l[i - 1] != null && s[i] != null && l[i] != null) {
        if (s[i - 1]! <= l[i - 1]! && s[i]! > l[i]!) g++
        if (s[i - 1]! >= l[i - 1]! && s[i]! < l[i]!) d++
      }
    }
    return { maShort: s, maLong: l, goldenCount: g, deathCount: d }
  }, [shortN, longN])

  const xAt = (idx: number) => 28 + idx * 23
  const yAt = (price: number) => 190 - (price - 9.7) * 50

  const toPolyline = (arr: Array<number | null>) =>
    arr
      .map((val, idx) => (val == null ? null : `${xAt(idx)},${yAt(val).toFixed(1)}`))
      .filter(Boolean)
      .join(' ')

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4 text-xs">
        <label className="flex items-center gap-2 text-secondary">
          <span>快线 MA({shortN})</span>
          <input
            type="range"
            min={3}
            max={10}
            value={shortN}
            onChange={(e) => {
              const v = Number(e.target.value)
              setShortN(v)
              if (v >= longN) setLongN(Math.min(20, v + 2))
            }}
            aria-label="快线周期"
            className="w-28 accent-blue-500"
          />
        </label>
        <label className="flex items-center gap-2 text-secondary">
          <span>慢线 MA({longN})</span>
          <input
            type="range"
            min={Math.max(shortN + 1, 8)}
            max={20}
            value={longN}
            onChange={e => setLongN(Number(e.target.value))}
            aria-label="慢线周期"
            className="w-28 accent-amber-500"
          />
        </label>
        <span className="ml-auto font-mono text-[11px] text-muted">
          样本金叉 {goldenCount} 次 · 死叉 {deathCount} 次
        </span>
      </div>

      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 640 205" className="w-full min-w-[500px] h-52 select-none" role="img" aria-label="交互式双均线图表">
          {[10.5, 11.5, 12.5].map(lvl => (
            <line key={lvl} x1={20} x2={620} y1={yAt(lvl)} y2={yAt(lvl)} stroke="hsl(var(--border))" strokeDasharray="3 3" />
          ))}

          {SAMPLE_OHLC.map((b, idx) => {
            const x = xAt(idx)
            const color = b.c >= b.o ? 'hsl(var(--bull))' : 'hsl(var(--bear))'
            const top = yAt(Math.max(b.o, b.c))
            const h = Math.max(2, Math.abs(yAt(b.o) - yAt(b.c)))
            return (
              <g key={idx}>
                <line x1={x} x2={x} y1={yAt(b.h)} y2={yAt(b.l)} stroke={color} strokeWidth="1.4" />
                <rect x={x - 4} y={top} width={8} height={h} fill={color} rx={1} />
              </g>
            )
          })}

          <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="2" points={toPolyline(maShort)} />
          <polyline fill="none" stroke="hsl(var(--warning))" strokeWidth="2" strokeDasharray="4 2" points={toPolyline(maLong)} />

          <g fontSize="10">
            <line x1={28} x2={44} y1={16} y2={16} stroke="hsl(var(--accent))" strokeWidth="2" />
            <text x={48} y={19} fill="hsl(var(--accent))">MA({shortN}) 快线</text>
            <line x1={125} x2={141} y1={16} y2={16} stroke="hsl(var(--warning))" strokeWidth="2" strokeDasharray="4 2" />
            <text x={145} y={19} fill="hsl(var(--warning))">MA({longN}) 慢线</text>
          </g>
        </svg>
      </div>
    </div>
  )
}

export function InteractiveBollDiagram() {
  const [mult, setMult] = useState(2.0)
  const period = 8

  const { mid, upper, lower } = useMemo(() => {
    const closes = SAMPLE_OHLC.map(b => b.c)
    const m = computeSma(closes, period)
    const u: Array<number | null> = []
    const l: Array<number | null> = []
    closes.forEach((_, idx) => {
      const mean = m[idx]
      if (mean == null) {
        u.push(null)
        l.push(null)
        return
      }
      let sq = 0
      for (let j = idx - period + 1; j <= idx; j++) sq += (closes[j] - mean) ** 2
      const std = Math.sqrt(sq / period)
      u.push(mean + mult * std)
      l.push(mean - mult * std)
    })
    return { mid: m, upper: u, lower: l }
  }, [mult])

  const xAt = (idx: number) => 28 + idx * 23
  const yAt = (price: number) => 195 - (price - 9.4) * 44
  const toLine = (arr: Array<number | null>) =>
    arr.map((v, i) => (v == null ? null : `${xAt(i)},${yAt(v).toFixed(1)}`)).filter(Boolean).join(' ')

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4 text-xs">
        <label className="flex items-center gap-2 text-secondary">
          <span>标准差带宽倍数 k = {mult.toFixed(1)}</span>
          <input
            type="range"
            min={1.4}
            max={2.6}
            step={0.1}
            value={mult}
            onChange={e => setMult(Number(e.target.value))}
            aria-label="布林带标准差倍数"
            className="w-32 accent-blue-500"
          />
        </label>
        <span className="font-mono text-[11px] text-muted">
          MID = MA({period}) · ±{mult.toFixed(1)}σ
        </span>
      </div>

      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 640 210" className="w-full min-w-[500px] h-52 select-none" role="img" aria-label="交互式布林带通道图">
          {/* Squeeze highlight box */}
          <rect
            x={xAt(7) - 8}
            y={yAt(10.8)}
            width={xAt(10) - xAt(7) + 16}
            height={yAt(10.1) - yAt(10.8)}
            fill="hsl(var(--warning) / 0.14)"
            stroke="hsl(var(--warning))"
            strokeDasharray="3 2"
          />
          <text x={xAt(8.5)} y={yAt(10.8) - 5} textAnchor="middle" fontSize="9.5" fill="hsl(var(--warning))">
            缩口变盘蓄势区
          </text>

          {SAMPLE_OHLC.map((b, idx) => {
            const x = xAt(idx)
            const color = b.c >= b.o ? 'hsl(var(--bull))' : 'hsl(var(--bear))'
            const top = yAt(Math.max(b.o, b.c))
            const h = Math.max(2, Math.abs(yAt(b.o) - yAt(b.c)))
            return (
              <g key={idx}>
                <line x1={x} x2={x} y1={yAt(b.h)} y2={yAt(b.l)} stroke={color} strokeWidth="1.4" />
                <rect x={x - 4} y={top} width={8} height={h} fill={color} rx={1} />
              </g>
            )
          })}

          <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="1.6" points={toLine(upper)} />
          <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="1.8" strokeDasharray="4 2" points={toLine(mid)} />
          <polyline fill="none" stroke="hsl(var(--bear))" strokeWidth="1.6" points={toLine(lower)} />

          <g fontSize="10">
            <text x={30} y={16} fill="hsl(var(--bull))">UPPER 上轨</text>
            <text x={112} y={16} fill="hsl(var(--accent))">MID 中轨</text>
            <text x={182} y={16} fill="hsl(var(--bear))">LOWER 下轨</text>
          </g>
        </svg>
      </div>
    </div>
  )
}

export function KellyCalculatorDiagram() {
  const [winRatePct, setWinRatePct] = useState(45)
  const [payoffRatio, setPayoffRatio] = useState(2.2)

  const p = winRatePct / 100
  const b = payoffRatio
  const expectancy = p * b - (1 - p)
  const profitFactor = (p * b) / Math.max(1e-6, 1 - p)
  const fullKelly = ((p * b - (1 - p)) / b) * 100
  const halfKelly = Math.max(0, fullKelly * 0.5)

  const zone =
    expectancy <= 0
      ? { label: '负期望策略（禁止交易）', color: 'text-bear' }
      : halfKelly >= 25
        ? { label: '高期望强优势区（建议封顶单票不超过 20%~25%）', color: 'text-bull' }
        : { label: '稳健正期望区（可按半凯利分配风险头寸）', color: 'text-accent' }

  const barWidthPct = Math.max(0, Math.min(100, fullKelly))

  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="space-y-1.5 rounded-btn border border-border bg-elevated/60 p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-secondary">交易胜率 p</span>
            <span className="font-mono font-semibold text-foreground">{winRatePct}%</span>
          </div>
          <input
            type="range"
            min={20}
            max={80}
            step={1}
            value={winRatePct}
            onChange={e => setWinRatePct(Number(e.target.value))}
            aria-label="交易胜率"
            className="w-full accent-blue-500"
          />
        </label>

        <label className="space-y-1.5 rounded-btn border border-border bg-elevated/60 p-3 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-secondary">平均盈亏比 b（赚/亏）</span>
            <span className="font-mono font-semibold text-foreground">{payoffRatio.toFixed(1)} : 1</span>
          </div>
          <input
            type="range"
            min={0.5}
            max={5.0}
            step={0.1}
            value={payoffRatio}
            onChange={e => setPayoffRatio(Number(e.target.value))}
            aria-label="平均盈亏比"
            className="w-full accent-blue-500"
          />
        </label>
      </div>

      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">数学期望值 E</div>
          <div className={`mt-0.5 font-mono text-[16px] leading-6 font-bold ${expectancy > 0 ? 'text-bull' : 'text-bear'}`} data-testid="kelly-expectancy">
            {expectancy >= 0 ? '+' : ''}{expectancy.toFixed(2)}R
          </div>
        </div>
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">盈利因子 PF</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-foreground">
            {profitFactor.toFixed(2)}
          </div>
        </div>
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">满凯利仓位 f*</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-foreground" data-testid="kelly-full">
            {fullKelly > 0 ? `${fullKelly.toFixed(1)}%` : '0.0%'}
          </div>
        </div>
        <div className="rounded-btn border border-accent/40 bg-accent/10 p-2.5">
          <div className="text-[11px] text-accent">推荐半凯利 (0.5·f*)</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-accent" data-testid="kelly-half">
            {halfKelly.toFixed(1)}%
          </div>
        </div>
      </div>

      <div className="space-y-1.5 rounded-btn border border-border bg-elevated/40 p-3">
        <div className="flex items-center justify-between text-xs">
          <span className="text-secondary">仓位安全刻度与系统评价：</span>
          <span className={`font-medium ${zone.color}`}>{zone.label}</span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-base">
          <div
            className="h-full rounded-full bg-gradient-to-r from-accent via-amber-500 to-bull transition-all"
            style={{ width: `${barWidthPct}%` }}
          />
        </div>
        <div className="flex justify-between text-[10px] text-muted font-mono">
          <span>0% (空仓)</span>
          <span>25% (单票稳健上限参考)</span>
          <span>50% (半仓极高波动)</span>
          <span>100% (满仓过载区)</span>
        </div>
      </div>
    </div>
  )
}
