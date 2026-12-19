import { useMemo, useState } from 'react'
import { cn } from '@/lib/cn'

type MerrillPhase = 'recovery' | 'overheat' | 'stagflation' | 'recession'

const MERRILL_PHASES: Record<
  MerrillPhase,
  {
    label: string
    macro: string
    bestAsset: string
    sectors: string
    note: string
    cx: number
    cy: number
  }
> = {
  recovery: {
    label: '复苏象限 (GDP↑ · CPI↓)',
    macro: '前期宽松政策生效，需求触底回升且通胀尚在低位，企业利润弹性最大而利率仍友善。',
    bestAsset: '股票 ＞ 债券 ＞ 商品 ＞ 现金',
    sectors: '科技成长、券商/非银、可选消费、先进制造',
    note: '权益“戴维斯双击”黄金时期，大胆切换向高弹性顺周期与成长资产。',
    cx: 120,
    cy: 74,
  },
  overheat: {
    label: '过热象限 (GDP↑ · CPI↑)',
    macro: '需求高涨推动产能逼近极限、通胀加速抬头，央行被迫开始收紧货币或加息抑制过热。',
    bestAsset: '大宗商品 ＞ 股票 ＞ 现金/债券',
    sectors: '有色铜铝、煤炭、油气、基础化工涨价链',
    note: '利率上行压制远期成长估值，上游资源品享“量价齐升”盈利对冲通胀。',
    cx: 240,
    cy: 74,
  },
  stagflation: {
    label: '滞胀象限 (GDP↓ · CPI↑)',
    macro: '经济增长下滑但通胀高企（如能源危机或成本推动通胀），央行既不能大幅印钞又压不住成本，股债双杀。',
    bestAsset: '现金 ＞ 黄金/商品 ＞ 债券 ＞ 股票',
    sectors: '黄金贵金属、油气资源、必选高股息公用事业',
    note: '风险收益比最差象限，控仓守现金与抗通胀黄金/高现金流资源为第一原则。',
    cx: 240,
    cy: 156,
  },
  recession: {
    label: '衰退象限 (GDP↓ · CPI↓)',
    macro: '需求不足带动通胀回落、产出下降，央行全面降准降息压低无风险收益率拯救信用。',
    bestAsset: '债券 ＞ 现金 ＞ 股票 ＞ 商品',
    sectors: '利率债(长久期国债)、电力高速红利、必选消费医药',
    note: '长端国债享“降息资本利得”牛市；股票端等待政策底与市场底筑底信号。',
    cx: 120,
    cy: 156,
  },
}

export function MerrillClockDiagram() {
  const [phase, setPhase] = useState<MerrillPhase>('recovery')
  const active = MERRILL_PHASES[phase]

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="美林投资时钟象限">
        {(['recovery', 'overheat', 'stagflation', 'recession'] as MerrillPhase[]).map(k => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={phase === k}
            onClick={() => setPhase(k)}
            className={cn(
              'rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
              phase === k
                ? 'border-accent bg-accent/15 text-accent'
                : 'border-border bg-elevated/60 text-secondary hover:text-foreground',
            )}
          >
            {MERRILL_PHASES[k].label.split(' ')[0]}
          </button>
        ))}
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-card border border-border bg-base/70 p-2">
          <svg viewBox="0 0 360 230" className="h-52 w-full select-none" role="img" aria-label="美林投资时钟四象限图">
            {/* Quadrant Boxes */}
            <rect
              x={38} y={32} width={142} height={83} rx={4}
              fill={phase === 'recovery' ? 'hsl(var(--bull) / 0.16)' : 'hsl(var(--elevated) / 0.45)'}
              stroke={phase === 'recovery' ? 'hsl(var(--bull))' : 'hsl(var(--border))'}
              strokeWidth={phase === 'recovery' ? 2 : 1}
              className="cursor-pointer"
              onClick={() => setPhase('recovery')}
            />
            <rect
              x={180} y={32} width={142} height={83} rx={4}
              fill={phase === 'overheat' ? 'hsl(var(--warning) / 0.16)' : 'hsl(var(--elevated) / 0.45)'}
              stroke={phase === 'overheat' ? 'hsl(var(--warning))' : 'hsl(var(--border))'}
              strokeWidth={phase === 'overheat' ? 2 : 1}
              className="cursor-pointer"
              onClick={() => setPhase('overheat')}
            />
            <rect
              x={180} y={115} width={142} height={83} rx={4}
              fill={phase === 'stagflation' ? 'hsl(var(--bear) / 0.16)' : 'hsl(var(--elevated) / 0.45)'}
              stroke={phase === 'stagflation' ? 'hsl(var(--bear))' : 'hsl(var(--border))'}
              strokeWidth={phase === 'stagflation' ? 2 : 1}
              className="cursor-pointer"
              onClick={() => setPhase('stagflation')}
            />
            <rect
              x={38} y={115} width={142} height={83} rx={4}
              fill={phase === 'recession' ? 'hsl(var(--accent) / 0.16)' : 'hsl(var(--elevated) / 0.45)'}
              stroke={phase === 'recession' ? 'hsl(var(--accent))' : 'hsl(var(--border))'}
              strokeWidth={phase === 'recession' ? 2 : 1}
              className="cursor-pointer"
              onClick={() => setPhase('recession')}
            />

            {/* Clock circle */}
            <circle cx={180} cy={115} r={54} fill="none" stroke="hsl(var(--accent) / 0.35)" strokeDasharray="3 3" />
            <line x1={180} y1={115} x2={active.cx} y2={active.cy} stroke="hsl(var(--accent))" strokeWidth="2.5" />
            <circle cx={180} cy={115} r={5} fill="hsl(var(--accent))" />

            {/* Axes labels */}
            <text x={180} y={20} textAnchor="middle" fontSize="10" fontWeight="600" fill="hsl(var(--bull))">GDP 经济增长 ↑ (复苏/过热)</text>
            <text x={180} y={216} textAnchor="middle" fontSize="10" fontWeight="600" fill="hsl(var(--bear))">GDP 经济增长 ↓ (衰退/滞胀)</text>
            <text x={18} y={115} textAnchor="middle" fontSize="9.5" fill="hsl(var(--fg-secondary))" transform="rotate(-90 18 115)">通胀 CPI ↓</text>
            <text x={342} y={115} textAnchor="middle" fontSize="9.5" fill="hsl(var(--warning))" transform="rotate(90 342 115)">通胀 CPI ↑</text>

            {/* Quadrant texts */}
            <text x={80} y={54} fontSize="11" fontWeight="700" fill="hsl(var(--fg-primary))">Ⅰ 复苏 · 股票王</text>
            <text x={218} y={54} fontSize="11" fontWeight="700" fill="hsl(var(--fg-primary))">Ⅱ 过热 · 商品王</text>
            <text x={218} y={182} fontSize="11" fontWeight="700" fill="hsl(var(--fg-primary))">Ⅲ 滞胀 · 现金王</text>
            <text x={80} y={182} fontSize="11" fontWeight="700" fill="hsl(var(--fg-primary))">Ⅳ 衰退 · 债券王</text>
          </svg>
        </div>

        <div className="space-y-2 rounded-card border border-border bg-elevated/50 p-3 text-xs">
          <div className="font-semibold text-foreground">{active.label}</div>
          <p className="leading-relaxed text-secondary">{active.macro}</p>
          <div className="rounded-btn border border-border/70 bg-base/60 p-2">
            <div className="text-[11px] text-muted">大类资产收益排序</div>
            <div className="mt-0.5 font-mono font-semibold text-accent">{active.bestAsset}</div>
          </div>
          <div className="rounded-btn border border-border/70 bg-base/60 p-2">
            <div className="text-[11px] text-muted">A 股典型占优风格/行业</div>
            <div className="mt-0.5 font-medium text-foreground">{active.sectors}</div>
          </div>
          <div className="text-[11px] text-warning">{active.note}</div>
        </div>
      </div>
    </div>
  )
}

export function M1M2ScissorsDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 185" className="h-44 w-full min-w-[460px] select-none" role="img" aria-label="M1与M2剪刀差示意图">
        <line x1={30} x2={570} y1={140} y2={140} stroke="hsl(var(--border))" />
        <line x1={30} x2={570} y1={95} y2={95} stroke="hsl(var(--border))" strokeDasharray="3 3" />
        {/* M2 relatively steady around 8-10% */}
        <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="2.2" points="35,76 140,72 240,68 340,74 440,78 555,74" />
        {/* M1 swings sharply */}
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.4" points="35,128 140,136 225,120 310,66 410,48 495,96 555,118" />
        <circle cx={225} cy={120} r={5} fill="hsl(var(--warning))" />
        <circle cx={310} cy={66} r={5} fill="hsl(var(--bull))" />
        <text x={45} y={64} fontSize="10" fontWeight="700" fill="hsl(var(--accent))">M2 广义货币增速（相对平稳）</text>
        <text x={365} y={40} fontSize="10" fontWeight="700" fill="hsl(var(--bull))">M1 活期活性资金大扩阔（企业活期激活→股市强牛）</text>
        <text x={165} y={158} fontSize="9.5" fill="hsl(var(--warning))">负剪刀差见底拐头：货币开始走出银行进入实体</text>
      </svg>
    </div>
  )
}

export function LiquidityTransmissionDiagram() {
  const [cycle, setCycle] = useState<'cut' | 'hike'>('cut')
  const isCut = cycle === 'cut'
  const nodes = isCut
    ? [
        { title: '1. 美联储利率', val: '开启降息通道 ↓', cls: 'border-accent/40 bg-accent/10 text-accent' },
        { title: '2. 10Y 美债利率', val: '无风险锚回落 ↓', cls: 'border-accent/40 bg-accent/10 text-accent' },
        { title: '3. 美元指数', val: 'DXY 趋弱回落 ↓', cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400' },
        { title: '4. 人民币/外部空间', val: '汇率掣肘减轻 · 央行宽松空间打开', cls: 'border-bull/40 bg-bull/10 text-bull' },
        { title: '5. A 股风格映射', val: '分母端提振 · 成长/港股/核心资产弹性', cls: 'border-bull/40 bg-bull/10 text-bull' },
      ]
    : [
        { title: '1. 美联储利率', val: '激进加息紧缩 ↑', cls: 'border-warning/40 bg-warning/10 text-warning' },
        { title: '2. 10Y 美债利率', val: '全球折现率飙升 ↑', cls: 'border-warning/40 bg-warning/10 text-warning' },
        { title: '3. 美元指数', val: '美元走强吸金 ↑', cls: 'border-bear/40 bg-bear/10 text-bear' },
        { title: '4. 人民币/利差', val: '利差倒挂 · 外资阶段回流美元资产', cls: 'border-bear/40 bg-bear/10 text-bear' },
        { title: '5. A 股风格映射', val: '长久期高估值成长承压 · 高股息防守', cls: 'border-border bg-elevated text-secondary' },
      ]

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => setCycle('cut')}
          className={cn(
            'rounded-btn border px-2.5 py-1 text-xs font-medium',
            isCut ? 'border-accent bg-accent/15 text-accent' : 'border-border bg-elevated/60 text-secondary',
          )}
        >
          美联储降息 / 宽松周期
        </button>
        <button
          type="button"
          onClick={() => setCycle('hike')}
          className={cn(
            'rounded-btn border px-2.5 py-1 text-xs font-medium',
            !isCut ? 'border-warning bg-warning/15 text-warning' : 'border-border bg-elevated/60 text-secondary',
          )}
        >
          美联储加息 / 紧缩周期
        </button>
      </div>

      <div className="grid gap-2 sm:grid-cols-5">
        {nodes.map(n => (
          <div key={n.title} className={cn('rounded-btn border p-2.5 text-xs', n.cls)}>
            <div className="text-[11px] font-semibold opacity-90">{n.title}</div>
            <div className="mt-1 font-medium leading-snug">{n.val}</div>
          </div>
        ))}
      </div>
    </div>
  )
}

export function ThreeBottomsDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 190" className="h-44 w-full min-w-[460px] select-none" role="img" aria-label="A股政策底市场底业绩底传导图">
        {/* Stock index curve */}
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.4" points="35,45 125,134 185,96 275,146 375,78 555,28" />
        {/* Corporate EPS lagging curve */}
        <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="2" strokeDasharray="5 3" points="35,62 180,98 310,136 420,152 555,104" />

        <circle cx={125} cy={134} r={5} fill="hsl(var(--warning))" />
        <text x={125} y={154} textAnchor="middle" fontSize="10" fontWeight="700" fill="hsl(var(--warning))">1. 政策底（脉冲反弹）</text>

        <circle cx={275} cy={146} r={5.5} fill="hsl(var(--bull))" />
        <text x={275} y={168} textAnchor="middle" fontSize="10" fontWeight="700" fill="hsl(var(--bull))">2. 市场底（二次探底不破/反转真底）</text>

        <circle cx={420} cy={152} r={5} fill="hsl(var(--accent))" />
        <text x={450} y={172} textAnchor="middle" fontSize="10" fontWeight="700" fill="hsl(var(--accent))">3. 业绩底（财报最晚确认见底）</text>

        <text x={45} y={24} fontSize="10" fill="hsl(var(--bull))">实线：股票指数（提前估值修复）</text>
        <text x={265} y={24} fontSize="10" fill="hsl(var(--accent))">虚线：企业净利润 EPS（滞后 1~2 季）</text>
      </svg>
    </div>
  )
}

export function DcfCalculatorDiagram() {
  const [fcf0, setFcf0] = useState(50)
  const [growthPct, setGrowthPct] = useState(15)
  const [waccPct, setWaccPct] = useState(9.5)
  const [perpPct, setPerpPct] = useState(2.5)

  const calc = useMemo(() => {
    const g = growthPct / 100
    const r = Math.max(perpPct / 100 + 0.015, waccPct / 100)
    const gp = perpPct / 100
    let explicitPv = 0
    let lastFcf = fcf0
    for (let t = 1; t <= 5; t++) {
      lastFcf = lastFcf * (1 + g)
      explicitPv += lastFcf / (1 + r) ** t
    }
    const terminalVal = (lastFcf * (1 + gp)) / (r - gp)
    const terminalPv = terminalVal / (1 + r) ** 5
    const total = explicitPv + terminalPv
    const terminalShare = (terminalPv / Math.max(1e-6, total)) * 100
    return { explicitPv, terminalPv, total, terminalShare, effectiveWacc: r * 100 }
  }, [fcf0, growthPct, waccPct, perpPct])

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 rounded-btn border border-border bg-elevated/60 p-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-secondary">初始自由现金流 FCF0</span>
            <span className="font-mono font-semibold text-foreground">{fcf0} 亿元</span>
          </div>
          <input type="range" min={10} max={200} step={5} value={fcf0} onChange={e => setFcf0(Number(e.target.value))} aria-label="初始自由现金流" className="w-full accent-blue-500" />
        </label>

        <label className="space-y-1 rounded-btn border border-border bg-elevated/60 p-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-secondary">前 5 年复合增速 g</span>
            <span className="font-mono font-semibold text-foreground">{growthPct}%</span>
          </div>
          <input type="range" min={0} max={30} step={1} value={growthPct} onChange={e => setGrowthPct(Number(e.target.value))} aria-label="前五年增速" className="w-full accent-blue-500" />
        </label>

        <label className="space-y-1 rounded-btn border border-border bg-elevated/60 p-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-secondary">折现率 WACC (贴现门槛)</span>
            <span className="font-mono font-semibold text-foreground">{calc.effectiveWacc.toFixed(1)}%</span>
          </div>
          <input type="range" min={6} max={14} step={0.5} value={waccPct} onChange={e => setWaccPct(Number(e.target.value))} aria-label="折现率WACC" className="w-full accent-blue-500" />
        </label>

        <label className="space-y-1 rounded-btn border border-border bg-elevated/60 p-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-secondary">永续增长率 g_perp</span>
            <span className="font-mono font-semibold text-foreground">{perpPct.toFixed(1)}%</span>
          </div>
          <input type="range" min={1} max={4} step={0.5} value={perpPct} onChange={e => setPerpPct(Number(e.target.value))} aria-label="永续增长率" className="w-full accent-blue-500" />
        </label>
      </div>

      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">1~5年现值和</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-foreground">{calc.explicitPv.toFixed(0)} 亿</div>
        </div>
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">永续终值折现 PV</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-foreground">{calc.terminalPv.toFixed(0)} 亿</div>
        </div>
        <div className="rounded-btn border border-accent/40 bg-accent/10 p-2.5">
          <div className="text-[11px] text-accent">估算企业内在总价值</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-accent" data-testid="dcf-total">
            {calc.total.toFixed(0)} 亿
          </div>
        </div>
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">终值占总价值比重</div>
          <div className={cn('mt-0.5 font-mono text-[16px] leading-6 font-bold', calc.terminalShare > 78 ? 'text-warning' : 'text-foreground')}>
            {calc.terminalShare.toFixed(1)}%
          </div>
        </div>
      </div>
    </div>
  )
}

export function ErpCalculatorDiagram() {
  const [pe, setPe] = useState(13.5)
  const [rf, setRf] = useState(2.1)

  const ep = 100 / pe
  const erp = ep - rf

  const zone =
    erp >= 5.5
      ? { label: '极端低估黄金击球区（股票隐含回报显著碾压国债）', color: 'text-bull' }
      : erp >= 4.0
        ? { label: '偏低配置性价比区（权益具备中期超额赔率）', color: 'text-accent' }
        : erp >= 2.5
          ? { label: '历史中性震荡区（看结构景气与精选个股 Alpha）', color: 'text-secondary' }
          : { label: '高估过热防御区（股债性价比偏向国债/现金保护）', color: 'text-warning' }

  const barPct = Math.max(4, Math.min(100, (erp / 8) * 100))

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="space-y-1 rounded-btn border border-border bg-elevated/60 p-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-secondary">指数 / 标的市盈率 PE (TTM)</span>
            <span className="font-mono font-semibold text-foreground">{pe.toFixed(1)}x</span>
          </div>
          <input type="range" min={8} max={35} step={0.5} value={pe} onChange={e => setPe(Number(e.target.value))} aria-label="市盈率PE" className="w-full accent-blue-500" />
        </label>

        <label className="space-y-1 rounded-btn border border-border bg-elevated/60 p-2.5 text-xs">
          <div className="flex justify-between">
            <span className="text-secondary">10 年期国债收益率 Rf</span>
            <span className="font-mono font-semibold text-foreground">{rf.toFixed(2)}%</span>
          </div>
          <input type="range" min={1.2} max={4.5} step={0.1} value={rf} onChange={e => setRf(Number(e.target.value))} aria-label="十年期国债收益率" className="w-full accent-blue-500" />
        </label>
      </div>

      <div className="grid grid-cols-3 gap-2.5">
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">股票盈利收益率 (1/PE)</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-foreground">{ep.toFixed(2)}%</div>
        </div>
        <div className="rounded-btn border border-border bg-base/70 p-2.5">
          <div className="text-[11px] text-muted">无风险利率锚 Rf</div>
          <div className="mt-0.5 font-mono text-[16px] leading-6 font-bold text-foreground">{rf.toFixed(2)}%</div>
        </div>
        <div className="rounded-btn border border-accent/40 bg-accent/10 p-2.5">
          <div className="text-[11px] text-accent">股债风险溢价 ERP</div>
          <div className={cn('mt-0.5 font-mono text-[16px] leading-6 font-bold', erp >= 4 ? 'text-bull' : 'text-accent')} data-testid="erp-value">
            {erp >= 0 ? '+' : ''}{erp.toFixed(2)}%
          </div>
        </div>
      </div>

      <div className="space-y-1.5 rounded-btn border border-border bg-elevated/40 p-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-secondary">估值温度判断：</span>
          <span className={`font-medium ${zone.color}`}>{zone.label}</span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-base">
          <div className="h-full rounded-full bg-gradient-to-r from-amber-500 via-accent to-bull transition-all" style={{ width: `${barPct}%` }} />
        </div>
      </div>
    </div>
  )
}

export function EfficientFrontierDiagram() {
  const [corr, setCorr] = useState(0.2)

  // Asset 1 (Bond/Defensive): ret=4%, vol=5%; Asset 2 (Equity): ret=11%, vol=18%
  const { pathPoints, minVolPt, maxSharpePt } = useMemo(() => {
    const r1 = 4
    const s1 = 5
    const r2 = 11
    const s2 = 18
    const rf = 2.2
    const pts: Array<{ w: number; vol: number; ret: number; sharpe: number }> = []
    for (let i = 0; i <= 25; i++) {
      const w2 = i / 25
      const w1 = 1 - w2
      const ret = w1 * r1 + w2 * r2
      const v = w1 * w1 * s1 * s1 + w2 * w2 * s2 * s2 + 2 * w1 * w2 * s1 * s2 * corr
      const vol = Math.sqrt(Math.max(0.1, v))
      pts.push({ w: w2, vol, ret, sharpe: (ret - rf) / vol })
    }
    const minP = pts.reduce((a, b) => (b.vol < a.vol ? b : a))
    const maxS = pts.reduce((a, b) => (b.sharpe > a.sharpe ? b : a))
    const xAt = (v: number) => 45 + (v / 20) * 510
    const yAt = (r: number) => 170 - ((r - 2) / 11) * 140
    return {
      pathPoints: pts.map(p => `${xAt(p.vol).toFixed(1)},${yAt(p.ret).toFixed(1)}`).join(' '),
      minVolPt: { x: xAt(minP.vol), y: yAt(minP.ret), vol: minP.vol, ret: minP.ret },
      maxSharpePt: { x: xAt(maxS.vol), y: yAt(maxS.ret), vol: maxS.vol, ret: maxS.ret, sharpe: maxS.sharpe },
    }
  }, [corr])

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
        <label className="flex items-center gap-2 text-secondary">
          <span>两类资产相关系数 ρ = {corr.toFixed(2)}</span>
          <input
            type="range"
            min={-0.6}
            max={1.0}
            step={0.1}
            value={corr}
            onChange={e => setCorr(Number(e.target.value))}
            aria-label="资产相关系数"
            className="w-36 accent-blue-500"
          />
        </label>
        <span className="font-mono text-[11px] text-accent">
          最小方差波动 {minVolPt.vol.toFixed(1)}% · 最大夏普组合 Sharpe {maxSharpePt.sharpe.toFixed(2)}
        </span>
      </div>

      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 600 195" className="h-44 w-full min-w-[440px] select-none" role="img" aria-label="马科维茨有效前沿">
          <line x1={45} x2={570} y1={170} y2={170} stroke="hsl(var(--border))" />
          <line x1={45} x2={45} y1={20} y2={170} stroke="hsl(var(--border))" />
          <text x={305} y={187} textAnchor="middle" fontSize="9.5" fill="hsl(var(--fg-muted))">组合年化波动率风险 σ (%) →</text>
          <text x={15} y={95} textAnchor="middle" fontSize="9.5" fill="hsl(var(--fg-muted))" transform="rotate(-90 15 95)">预期收益 R (%)</text>

          <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="2.6" points={pathPoints} />
          <circle cx={minVolPt.x} cy={minVolPt.y} r={5} fill="hsl(var(--emerald-400, 152 67% 45%))" stroke="hsl(var(--surface))" strokeWidth="1.5" />
          <text x={Math.max(55, minVolPt.x - 10)} y={minVolPt.y + 15} fontSize="9.5" fill="hsl(var(--bear))">最小波动率组合</text>

          <circle cx={maxSharpePt.x} cy={maxSharpePt.y} r={5.5} fill="hsl(var(--bull))" stroke="hsl(var(--surface))" strokeWidth="1.5" />
          <text x={maxSharpePt.x + 8} y={maxSharpePt.y - 6} fontSize="9.5" fontWeight="700" fill="hsl(var(--bull))">切点最大夏普组合</text>
        </svg>
      </div>
    </div>
  )
}

export function YieldCurveDiagram() {
  const [shape, setShape] = useState<'normal' | 'flat' | 'inverted'>('normal')
  const curves = {
    normal: { pts: '60,132 160,115 280,88 410,64 530,48', label: '正常陡峭（长端＞短端）：经济扩张预期稳健，银行借短放长意愿高。', color: 'hsl(var(--accent))' },
    flat: { pts: '60,82 160,80 280,78 410,76 530,74', label: '曲线平坦化：短端被加息大幅抬高、长端增长预期降温，周期即将切换信号。', color: 'hsl(var(--warning))' },
    inverted: { pts: '60,48 160,54 280,76 410,96 530,104', label: '长短端收益率倒挂（2Y＞10Y）：聪明钱押注紧缩即将诱发实体衰退与未来降息！', color: 'hsl(var(--bear))' },
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {(['normal', 'flat', 'inverted'] as const).map(k => (
          <button
            key={k}
            type="button"
            onClick={() => setShape(k)}
            className={cn(
              'rounded-btn border px-2.5 py-1 text-xs font-medium',
              shape === k ? 'border-accent bg-accent/15 text-accent' : 'border-border bg-elevated/60 text-secondary',
            )}
          >
            {k === 'normal' ? '正常陡峭 · 扩张' : k === 'flat' ? '平坦化 · 过渡' : '倒挂 · 衰退预警'}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 580 165" className="h-40 w-full min-w-[440px] select-none" role="img" aria-label="国债收益率曲线">
          <line x1={40} x2={550} y1={142} y2={142} stroke="hsl(var(--border))" />
          <polyline fill="none" stroke={curves[shape].color} strokeWidth="2.8" points={curves[shape].pts} />
          {[
            { x: 60, l: '1Y' },
            { x: 160, l: '2Y' },
            { x: 280, l: '5Y' },
            { x: 410, l: '10Y' },
            { x: 530, l: '30Y' },
          ].map(t => (
            <text key={t.l} x={t.x} y={156} textAnchor="middle" fontSize="10" fill="hsl(var(--fg-muted))">{t.l}</text>
          ))}
        </svg>
      </div>
      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs text-secondary">{curves[shape].label}</p>
    </div>
  )
}

export function OptionPayoffDiagram() {
  const [strategy, setStrategy] = useState<'call' | 'put' | 'covered' | 'protective'>('call')
  const map = {
    call: { pts: '40,122 280,122 540,28', label: '买入看涨期权 (Long Call)：最多亏掉有限权利金，标的大涨时享受无限加速向上凸性。', c: 'hsl(var(--bull))' },
    put: { pts: '40,28 280,122 540,122', label: '买入看跌期权 (Long Put)：市场暴跌时充当组合保险，亏损上限仅限于少量权利金。', c: 'hsl(var(--bear))' },
    covered: { pts: '40,148 310,64 540,64', label: '备兑开仓 (Covered Call：现货+卖出虚值Call)：温和震荡市用权利金稳增收益，但放弃超过行权价后的超额暴涨。', c: 'hsl(var(--accent))' },
    protective: { pts: '40,118 280,118 540,36', label: '保护性看跌 (现货+买入Put)：锁定组合向下最大回撤下限（截断尾部肥尾黑天鹅），同时保留向上弹性。', c: 'hsl(var(--warning))' },
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        {(['call', 'put', 'covered', 'protective'] as const).map(k => (
          <button
            key={k}
            type="button"
            onClick={() => setStrategy(k)}
            className={cn(
              'rounded-btn border px-2.5 py-1 text-xs font-medium',
              strategy === k ? 'border-accent bg-accent/15 text-accent' : 'border-border bg-elevated/60 text-secondary',
            )}
          >
            {k === 'call' ? 'Long Call' : k === 'put' ? 'Long Put' : k === 'covered' ? '备兑开仓' : '保护性看跌'}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 580 170" className="h-40 w-full min-w-[440px] select-none" role="img" aria-label="期权到期损益曲线">
          <line x1={30} x2={555} y1={100} y2={100} stroke="hsl(var(--border))" strokeDasharray="3 3" />
          <line x1={280} x2={280} y1={18} y2={145} stroke="hsl(var(--border))" strokeDasharray="3 3" />
          <text x={280} y={160} textAnchor="middle" fontSize="10" fill="hsl(var(--fg-muted))">行权价 K（横轴：到期标的价格 →）</text>
          <text x={42} y={94} fontSize="9.5" fill="hsl(var(--fg-muted))">盈亏 0 线</text>
          <polyline fill="none" stroke={map[strategy].c} strokeWidth="2.8" strokeLinejoin="round" points={map[strategy].pts} />
        </svg>
      </div>
      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs text-secondary">{map[strategy].label}</p>
    </div>
  )
}

export function MultiTimeframeDiagram() {
  const frames = [
    { title: '1. 周线定势 (潮汐方向)', desc: '周线 EMA 多头向上，过滤逆势反弹杂波', pts: '10,75 40,60 70,42 100,26 135,16', c: 'hsl(var(--bull))', mark: null },
    { title: '2. 日线定区 (结构支撑)', desc: '回踩日线前期突破平台与 MA20 区域', pts: '10,66 45,28 80,45 105,54 135,34', c: 'hsl(var(--accent))', mark: { x: 105, y: 54 } },
    { title: '3. 60分钟找扳机 (精准入场)', desc: '放量突破下降小斜线再动手，窄止损高赔率', pts: '10,30 40,56 70,64 100,52 135,20', c: 'hsl(var(--warning))', mark: { x: 100, y: 52 } },
  ]
  return (
    <div className="grid gap-2.5 sm:grid-cols-3">
      {frames.map(f => (
        <div key={f.title} className="rounded-card border border-border bg-base/70 p-2.5">
          <div className="text-xs font-semibold text-foreground">{f.title}</div>
          <svg viewBox="0 0 145 90" className="my-1.5 h-24 w-full" role="img" aria-label={f.title}>
            <line x1={6} x2={139} y1={78} y2={78} stroke="hsl(var(--border))" />
            <polyline fill="none" stroke={f.c} strokeWidth="2.2" points={f.pts} />
            {f.mark && <circle cx={f.mark.x} cy={f.mark.y} r={4.5} fill="hsl(var(--bull))" />}
          </svg>
          <div className="text-[11px] leading-snug text-secondary">{f.desc}</div>
        </div>
      ))}
    </div>
  )
}

export function IchimokuCloudDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 180" className="h-44 w-full min-w-[440px] select-none" role="img" aria-label="一目均衡表云层图">
        {/* Kumo Cloud polygon (bearish to bullish transition) */}
        <polygon
          points="260,115 330,98 400,82 475,70 555,62 555,95 475,105 400,114 330,118 260,104"
          fill="hsl(var(--accent) / 0.18)"
          stroke="hsl(var(--accent) / 0.5)"
        />
        {/* Price rising above cloud */}
        <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2.2" points="35,142 115,126 195,134 265,98 335,76 410,60 465,42" />
        {/* Tenkan & Kijun */}
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="1.6" points="35,145 115,132 195,130 265,104 335,84 410,68 465,52" />
        <polyline fill="none" stroke="hsl(var(--warning))" strokeWidth="1.6" strokeDasharray="3 2" points="35,148 115,138 195,136 265,116 335,98 410,82 465,68" />
        <text x={455} y={118} fontSize="10" fontWeight="700" fill="hsl(var(--accent))">未来云层(Kumo)支撑垫</text>
        <text x={320} y={42} fontSize="10" fill="hsl(var(--bull))">价格站稳云层上方 + 转换线上穿基准线</text>
      </svg>
    </div>
  )
}
