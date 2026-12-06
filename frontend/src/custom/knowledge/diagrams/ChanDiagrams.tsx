import { useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { cn } from '@/lib/cn'

const CHAN_STEPS = [
  {
    key: 'raw',
    label: '1.原始K线',
    summary: '未处理的原始 K 线序列存在孕线/被包含K线（如 K4 被 K3 包含、K10 被 K9 包含），若直接找分型会制造大量无效锯齿噪音。',
  },
  {
    key: 'merge',
    label: '2.包含处理',
    summary: '按照“先合并先处理、不隔山打牛”原则：上升途中取两根最高价与较高低点（高高），下降途中取最低价与较低高点（低低）。图中虚线框为合并后的等高区间。',
  },
  {
    key: 'fractal',
    label: '3.顶底分型',
    summary: '在合并后的无包含 K 线序列中标出中枢候选极点：中间高于两侧为顶分型（琥珀色向下箭头），中间低于两侧为底分型（蓝/红向上标注）。',
  },
  {
    key: 'stroke',
    label: '4.严格连笔',
    summary: '相邻顶底分型必须不共用K线且至少包含 5 根非包含 K 线（间隔索引差 >= 4）。连接一顶一底即形成无歧义的蓝色缠论笔序列。',
  },
  {
    key: 'center',
    label: '5.中枢成型',
    summary: '连续三笔（上下上或下上下）价格区间发生重叠，其交集 [ZD, ZG] 形成浅蓝矩形框即缠论中枢；后续回踩不破 ZG 即为三买机会。',
  },
] as const

// Sample OHLC bars chosen to clearly show: containment merge, bottom -> top -> bottom -> top fractals & overlapping center
const CHAN_SAMPLE_BARS = [
  { x: 35, o: 11.4, h: 11.6, l: 11.0, c: 11.1 },
  { x: 65, o: 11.1, h: 11.2, l: 10.6, c: 10.7 },
  { x: 95, o: 10.7, h: 10.8, l: 10.1, c: 10.2 }, // bottom fractal
  { x: 125, o: 10.3, h: 10.7, l: 10.2, c: 10.5 }, // contained inside next bar? let's make bar 4 contain bar 5
  { x: 155, o: 10.5, h: 10.65, l: 10.3, c: 10.55 }, // contained by bar 3 (0-indexed: idx 3 h=10.7,l=10.2; idx 4 h=10.65,l=10.3 -> contained!)
  { x: 185, o: 10.6, h: 11.3, l: 10.55, c: 11.2 },
  { x: 215, o: 11.2, h: 11.9, l: 11.1, c: 11.8 },
  { x: 245, o: 11.8, h: 12.6, l: 11.7, c: 12.5 }, // top fractal 1
  { x: 275, o: 12.4, h: 12.5, l: 11.9, c: 12.0 },
  { x: 305, o: 12.0, h: 12.1, l: 11.5, c: 11.6 },
  { x: 335, o: 11.6, h: 11.8, l: 11.1, c: 11.2 },
  { x: 365, o: 11.2, h: 11.35, l: 10.9, c: 11.05 }, // bottom fractal 2
  { x: 395, o: 11.1, h: 11.7, l: 11.0, c: 11.6 },
  { x: 425, o: 11.6, h: 12.2, l: 11.5, c: 12.1 },
  { x: 455, o: 12.1, h: 12.75, l: 12.0, c: 12.65 }, // top fractal 2 (overlapping leg 2)
  { x: 485, o: 12.6, h: 12.65, l: 12.1, c: 12.2 },
  { x: 515, o: 12.2, h: 12.3, l: 11.75, c: 11.85 },
  { x: 545, o: 11.85, h: 12.05, l: 11.45, c: 11.6 }, // bottom fractal 3
  { x: 575, o: 11.65, h: 12.45, l: 11.6, c: 12.4 },
  { x: 605, o: 12.4, h: 13.15, l: 12.35, c: 13.05 }, // breakout
] as const

const priceToY = (p: number) => 195 - (p - 9.8) * 50

export function ChanStepperDiagram() {
  const [stepIdx, setStepIdx] = useState(0)
  const step = CHAN_STEPS[stepIdx]

  const fractalPoints = [
    { x: 95, y: priceToY(10.1), top: false, label: '底分型1' },
    { x: 245, y: priceToY(12.6), top: true, label: '顶分型1' },
    { x: 365, y: priceToY(10.9), top: false, label: '底分型2' },
    { x: 455, y: priceToY(12.75), top: true, label: '顶分型2' },
    { x: 545, y: priceToY(11.45), top: false, label: '底分型3' },
  ]

  const strokeLine = [
    `${95},${priceToY(10.1)}`,
    `${245},${priceToY(12.6)}`,
    `${365},${priceToY(10.9)}`,
    `${455},${priceToY(12.75)}`,
    `${545},${priceToY(11.45)}`,
    `${605},${priceToY(13.15)}`,
  ].join(' ')

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="缠论推导步骤">
          {CHAN_STEPS.map((item, idx) => (
            <button
              key={item.key}
              type="button"
              role="tab"
              aria-selected={stepIdx === idx}
              onClick={() => setStepIdx(idx)}
              className={cn(
                'rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
                stepIdx === idx
                  ? 'border-accent bg-accent/15 text-accent'
                  : 'border-border bg-elevated/60 text-secondary hover:text-foreground',
              )}
            >
              {item.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={stepIdx === 0}
            onClick={() => setStepIdx(i => Math.max(0, i - 1))}
            className="inline-flex items-center gap-0.5 rounded-btn border border-border bg-elevated px-2 py-1 text-xs text-secondary hover:text-foreground disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
            上一步
          </button>
          <button
            type="button"
            disabled={stepIdx === CHAN_STEPS.length - 1}
            onClick={() => setStepIdx(i => Math.min(CHAN_STEPS.length - 1, i + 1))}
            className="inline-flex items-center gap-0.5 rounded-btn border border-border bg-elevated px-2 py-1 text-xs text-secondary hover:text-foreground disabled:opacity-40"
          >
            下一步
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 640 220" className="w-full min-w-[500px] h-52 select-none" role="img" aria-label="缠论分型笔中枢步进演示">
          {/* Grid lines */}
          {[10.5, 11.5, 12.5].map((lvl) => (
            <g key={lvl}>
              <line x1={20} x2={625} y1={priceToY(lvl)} y2={priceToY(lvl)} stroke="hsl(var(--border))" strokeDasharray="3 3" />
              <text x={4} y={priceToY(lvl) + 3} fontSize="9" fill="hsl(var(--fg-muted))">{lvl.toFixed(1)}</text>
            </g>
          ))}

          {/* Step 5: Center band [ZD=11.45, ZG=12.6] */}
          {stepIdx >= 4 && (
            <g>
              <rect
                x={245}
                y={priceToY(12.6)}
                width={300}
                height={priceToY(11.45) - priceToY(12.6)}
                fill="hsl(var(--accent) / 0.14)"
                stroke="hsl(var(--accent))"
                strokeWidth="1.2"
                strokeDasharray="4 3"
              />
              <text x={365} y={priceToY(12.6) - 6} textAnchor="middle" fontSize="10" fill="hsl(var(--accent))" fontWeight="600">
                中枢上沿 ZG=12.60
              </text>
              <text x={450} y={priceToY(11.45) + 14} textAnchor="middle" fontSize="10" fill="hsl(var(--accent))" fontWeight="600">
                中枢下沿 ZD=11.45
              </text>
            </g>
          )}

          {/* Step 2+: Containment merge highlight */}
          {stepIdx >= 1 && (
            <g>
              <rect
                x={113}
                y={priceToY(10.75)}
                width={54}
                height={priceToY(10.18) - priceToY(10.75)}
                rx={4}
                fill="hsl(var(--warning) / 0.14)"
                stroke="hsl(var(--warning))"
                strokeWidth="1.2"
                strokeDasharray="3 2"
              />
              <text x={115} y={priceToY(10.18) + 13} fontSize="9" fill="hsl(var(--warning))">
                包含合并(高高)
              </text>
            </g>
          )}

          {/* Candlesticks */}
          {CHAN_SAMPLE_BARS.map((bar, idx) => {
            const up = bar.c >= bar.o
            const color = up ? 'hsl(var(--bull))' : 'hsl(var(--bear))'
            const yTop = priceToY(Math.max(bar.o, bar.c))
            const bodyH = Math.max(2, Math.abs(priceToY(bar.o) - priceToY(bar.c)))
            const isMergedVictim = stepIdx >= 1 && idx === 4
            return (
              <g key={bar.x} opacity={isMergedVictim ? 0.38 : 1}>
                <line x1={bar.x} x2={bar.x} y1={priceToY(bar.h)} y2={priceToY(bar.l)} stroke={color} strokeWidth="1.5" />
                <rect x={bar.x - 5} y={yTop} width={10} height={bodyH} fill={color} rx={1} />
              </g>
            )
          })}

          {/* Step 4+: Strokes */}
          {stepIdx >= 3 && (
            <polyline
              fill="none"
              stroke="hsl(var(--accent))"
              strokeWidth="2.2"
              strokeLinejoin="round"
              points={strokeLine}
            />
          )}

          {/* Step 3+: Fractals */}
          {stepIdx >= 2 && fractalPoints.map((pt) => (
            <g key={pt.label}>
              <circle
                cx={pt.x}
                cy={pt.y}
                r={4.5}
                fill="hsl(var(--warning))"
                stroke="hsl(var(--surface))"
                strokeWidth="1.5"
              />
              <text
                x={pt.x}
                y={pt.top ? pt.y - 9 : pt.y + 15}
                textAnchor="middle"
                fontSize="9.5"
                fontWeight="600"
                fill="hsl(var(--warning))"
              >
                {pt.label}
              </text>
            </g>
          ))}
        </svg>
      </div>

      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs leading-relaxed text-secondary">
        <span className="font-semibold text-foreground">{step.label}：</span>
        {step.summary}
      </p>
    </div>
  )
}

type BuyPointKey = 'b1' | 'b2' | 'b3' | 'div'

const BUY_POINTS: Record<BuyPointKey, { label: string; desc: string }> = {
  b1: {
    label: '一买 · 趋势背驰底',
    desc: '在最后一个下跌中枢下方跌出新低（b 段创出新低），但相比进入段（a 段）下跌幅度明显收窄且下方 MACD 绿柱面积显著萎缩，形成趋势背驰第一类买点。',
  },
  b2: {
    label: '二买 · 回踩不创新低',
    desc: '一买出现反弹拉起后，首次向下回踩不跌破一买最低点，确认空头无力再创新低。这是胜率与安全度最高、最适合右侧稳健交易者的核心买点。',
  },
  b3: {
    label: '三买 · 脱离中枢回踩',
    desc: '价格放量向上脱离原有中枢 B，随后首次缩量回踩低点稳稳守在中枢上沿 ZG 之上。三买代表中枢正式上移、主升爆发临界点；若跌回中枢内则立刻失效。',
  },
  div: {
    label: '背驰力度比较（a vs b）',
    desc: '判断背驰必须比较中枢前后两段同向运动：下跌进入段 a 与创新低离开段 b，当 price(b) 创新低而 |MACD面积(b)| << |MACD面积(a)| 且绿柱高度变矮，即发生动能衰减背驰。',
  },
}

export function ChanBuySellDiagram() {
  const [selected, setSelected] = useState<BuyPointKey>('b1')

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {(Object.keys(BUY_POINTS) as BuyPointKey[]).map((key) => (
          <button
            key={key}
            type="button"
            onClick={() => setSelected(key)}
            className={cn(
              'rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
              selected === key
                ? 'border-accent bg-accent/15 text-accent'
                : 'border-border bg-elevated/60 text-secondary hover:text-foreground',
            )}
          >
            {BUY_POINTS[key].label}
          </button>
        ))}
      </div>

      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 640 245" className="w-full min-w-[500px] h-56 select-none" role="img" aria-label="缠论三类买点与MACD背驰对比图">
          {/* Upper pane: Price */}
          <text x={10} y={16} fontSize="10" fill="hsl(var(--fg-muted))">价格走势与中枢</text>
          {/* Down Center A */}
          <rect
            x={100}
            y={56}
            width={110}
            height={36}
            fill="hsl(var(--border) / 0.35)"
            stroke="hsl(var(--fg-muted))"
            strokeDasharray="3 3"
          />
          <text x={155} y={77} textAnchor="middle" fontSize="9.5" fill="hsl(var(--fg-secondary))">下跌中枢 A</text>

          {/* Up Center B */}
          <rect
            x={365}
            y={72}
            width={105}
            height={36}
            fill="hsl(var(--accent) / 0.14)"
            stroke="hsl(var(--accent))"
            strokeDasharray="3 3"
          />
          <text x={417} y={93} textAnchor="middle" fontSize="9.5" fill="hsl(var(--accent))">上涨中枢 B (ZG=108)</text>

          {/* Price path */}
          <polyline
            fill="none"
            stroke="hsl(var(--fg-primary))"
            strokeWidth="2"
            points="35,28 100,82 140,56 175,92 210,60 250,136 305,94 335,118 395,72 435,108 470,74 510,36 538,62 595,20"
          />

          {/* Segment a vs b highlights */}
          <line
            x1={35} y1={28} x2={100} y2={82}
            stroke={selected === 'div' ? 'hsl(var(--warning))' : 'transparent'}
            strokeWidth="4"
          />
          <line
            x1={210} y1={60} x2={250} y2={136}
            stroke={selected === 'div' ? 'hsl(var(--bull))' : 'transparent'}
            strokeWidth="4"
          />
          {selected === 'div' && (
            <>
              <text x={60} y={48} fontSize="10" fontWeight="700" fill="hsl(var(--warning))">进入段 a</text>
              <text x={242} y={96} fontSize="10" fontWeight="700" fill="hsl(var(--bull))">背驰段 b</text>
            </>
          )}

          {/* Buy point markers */}
          {[
            { key: 'b1' as const, x: 250, y: 136, label: '一买', color: 'hsl(var(--bull))' },
            { key: 'b2' as const, x: 335, y: 118, label: '二买', color: 'hsl(var(--warning))' },
            { key: 'b3' as const, x: 538, y: 62, label: '三买', color: 'hsl(var(--accent))' },
          ].map((pt) => {
            const active = selected === pt.key
            return (
              <g key={pt.key}>
                <circle
                  cx={pt.x}
                  cy={pt.y}
                  r={active ? 7 : 5}
                  fill={pt.color}
                  stroke="hsl(var(--surface))"
                  strokeWidth="2"
                />
                {active && (
                  <circle cx={pt.x} cy={pt.y} r={12} fill="none" stroke={pt.color} strokeWidth="1.5" strokeDasharray="3 2" />
                )}
                <text x={pt.x} y={pt.y + 20} textAnchor="middle" fontSize="10.5" fontWeight="700" fill={pt.color}>
                  {pt.label}
                </text>
              </g>
            )
          })}

          {/* Separator & MACD pane */}
          <line x1={20} x2={620} y1={164} y2={164} stroke="hsl(var(--border))" />
          <text x={10} y={176} fontSize="10" fill="hsl(var(--fg-muted))">MACD 动量柱（面积比较）</text>
          <line x1={25} x2={620} y1={198} y2={198} stroke="hsl(var(--border))" strokeDasharray="2 2" />

          {/* Hist bars under segment a (big green area) */}
          {[45, 58, 71, 84, 97, 110].map((x, idx) => {
            const h = [16, 28, 35, 32, 22, 12][idx]
            return (
              <rect
                key={x}
                x={x}
                y={198}
                width={8}
                height={h}
                fill="hsl(var(--bear))"
                opacity={selected === 'div' ? 1 : 0.72}
              />
            )
          })}
          {/* Hist bars under segment b (much smaller green area) */}
          {[215, 228, 241, 254].map((x, idx) => {
            const h = [9, 14, 11, 5][idx]
            return (
              <rect
                key={x}
                x={x}
                y={198}
                width={8}
                height={h}
                fill="hsl(var(--bear))"
                opacity={selected === 'div' || selected === 'b1' ? 1 : 0.72}
              />
            )
          })}
          {/* Red bars for rebound */}
          {[280, 293, 306, 480, 493, 506, 519, 560, 573, 586].map((x, idx) => {
            const h = [10, 16, 12, 14, 22, 25, 18, 16, 26, 30][idx]
            return <rect key={x} x={x} y={198 - h} width={8} height={h} fill="hsl(var(--bull))" opacity={0.85} />
          })}

          <text x={78} y={240} textAnchor="middle" fontSize="9.5" fill="hsl(var(--bear))">a段绿柱面积大</text>
          <text x={235} y={240} textAnchor="middle" fontSize="9.5" fill="hsl(var(--warning))">b段绿柱面积萎缩(背驰)</text>
        </svg>
      </div>

      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs leading-relaxed text-secondary">
        <span className="font-semibold text-foreground">{BUY_POINTS[selected].label}：</span>
        {BUY_POINTS[selected].desc}
      </p>
    </div>
  )
}
