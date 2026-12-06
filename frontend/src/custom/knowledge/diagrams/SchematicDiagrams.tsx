import { useState } from 'react'
import { cn } from '@/lib/cn'

function TabRow<T extends string>({
  items,
  value,
  onChange,
}: {
  items: ReadonlyArray<{ id: T; label: string }>
  value: T
  onChange: (v: T) => void
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map(it => (
        <button
          key={it.id}
          type="button"
          onClick={() => onChange(it.id)}
          className={cn(
            'rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
            value === it.id
              ? 'border-accent bg-accent/15 text-accent'
              : 'border-border bg-elevated/60 text-secondary hover:text-foreground',
          )}
        >
          {it.label}
        </button>
      ))}
    </div>
  )
}

export function CandlestickPatternDiagram() {
  const [tab, setTab] = useState<'hammer' | 'doji' | 'engulf' | 'star' | 'morning'>('hammer')
  const info: Record<typeof tab, { title: string; note: string }> = {
    hammer: { title: '锤子线 (Hammer)', note: '连续下跌后出现：盘中大幅杀跌后被买盘强力收复，留下实体 2 倍以上下影线，空头动能衰减信号。' },
    doji: { title: '十字星 (Doji)', note: '开盘价几乎等于收盘价，多空势均力敌。低位缩量十字常酝酿止跌，高位巨量长影十字警惕滞涨分歧。' },
    engulf: { title: '看涨吞没 (Bullish Engulfing)', note: '第二根放量长阳实体完全吞没前一日阴线实体，代表多头主动反扑并一举收复前日失地。' },
    star: { title: '射击之星 (Shooting Star)', note: '连续大涨高位出现长上影线，反映日内冲高遭兑现盘狠砸回落，短线追高资金直接被套在日内高点。' },
    morning: { title: '早晨之星 (Morning Star)', note: '经典三K组合：长阴杀跌 → 跳空犹豫小星线 → 反攻长阳深入第一根阴线实体内部。' },
  }

  return (
    <div className="space-y-3">
      <TabRow
        value={tab}
        onChange={setTab}
        items={[
          { id: 'hammer', label: '锤子线' },
          { id: 'doji', label: '十字星' },
          { id: 'engulf', label: '看涨吞没' },
          { id: 'star', label: '射击之星' },
          { id: 'morning', label: '早晨之星' },
        ]}
      />
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 600 185" className="w-full min-w-[440px] h-44 select-none" role="img" aria-label={info[tab].title}>
          <line x1={25} x2={575} y1={160} y2={160} stroke="hsl(var(--border))" />
          {tab === 'hammer' && (
            <g>
              <line x1={160} x2={160} y1={35} y2={92} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={148} y={42} width={24} height={42} fill="hsl(var(--bear))" rx={2} />
              <line x1={230} x2={230} y1={72} y2={125} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={218} y={78} width={24} height={40} fill="hsl(var(--bear))" rx={2} />
              {/* Hammer */}
              <line x1={320} x2={320} y1={96} y2={152} stroke="hsl(var(--bull))" strokeWidth="2.5" />
              <rect x={306} y={98} width={28} height={16} fill="hsl(var(--bull))" rx={2} />
              <rect x={294} y={90} width={52} height={68} fill="none" stroke="hsl(var(--accent))" strokeDasharray="4 3" rx={4} />
              <text x={320} y={78} textAnchor="middle" fontSize="11" fontWeight="700" fill="hsl(var(--accent))">长下影(≥2x实体)</text>
              {/* Confirm bar */}
              <line x1={410} x2={410} y1={58} y2={112} stroke="hsl(var(--bull))" strokeWidth="2" />
              <rect x={398} y={64} width={24} height={40} fill="hsl(var(--bull))" rx={2} />
            </g>
          )}
          {tab === 'doji' && (
            <g>
              <line x1={180} x2={180} y1={30} y2={95} stroke="hsl(var(--bull))" strokeWidth="2" />
              <rect x={168} y={38} width={24} height={50} fill="hsl(var(--bull))" rx={2} />
              <line x1={290} x2={290} y1={22} y2={78} stroke="hsl(var(--warning))" strokeWidth="2.4" />
              <line x1={270} x2={310} y1={48} y2={48} stroke="hsl(var(--warning))" strokeWidth="4" />
              <text x={290} y={100} textAnchor="middle" fontSize="11" fontWeight="700" fill="hsl(var(--warning))">开收几乎同价 · 均衡十字</text>
              <line x1={400} x2={400} y1={46} y2={115} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={388} y={54} width={24} height={52} fill="hsl(var(--bear))" rx={2} />
            </g>
          )}
          {tab === 'engulf' && (
            <g>
              <line x1={190} x2={190} y1={65} y2={125} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={178} y={74} width={24} height={42} fill="hsl(var(--bear))" rx={2} />
              <line x1={295} x2={295} y1={62} y2={132} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={283} y={76} width={24} height={44} fill="hsl(var(--bear))" rx={2} />
              <line x1={355} x2={355} y1={40} y2={138} stroke="hsl(var(--bull))" strokeWidth="2.4" />
              <rect x={340} y={48} width={30} height={82} fill="hsl(var(--bull))" rx={2} />
              <text x={355} y={32} textAnchor="middle" fontSize="11" fontWeight="700" fill="hsl(var(--bull))">大阳线完整吞没前阴</text>
            </g>
          )}
          {tab === 'star' && (
            <g>
              <line x1={190} x2={190} y1={85} y2={140} stroke="hsl(var(--bull))" strokeWidth="2" />
              <rect x={178} y={92} width={24} height={42} fill="hsl(var(--bull))" rx={2} />
              <line x1={295} x2={295} y1={24} y2={88} stroke="hsl(var(--bear))" strokeWidth="2.4" />
              <rect x={281} y={68} width={28} height={15} fill="hsl(var(--bear))" rx={2} />
              <rect x={268} y={18} width={54} height={74} fill="none" stroke="hsl(var(--warning))" strokeDasharray="4 3" rx={4} />
              <text x={295} y={110} textAnchor="middle" fontSize="11" fontWeight="700" fill="hsl(var(--warning))">高位长上影遇阻</text>
              <line x1={400} x2={400} y1={70} y2={135} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={388} y={78} width={24} height={48} fill="hsl(var(--bear))" rx={2} />
            </g>
          )}
          {tab === 'morning' && (
            <g>
              <line x1={185} x2={185} y1={42} y2={116} stroke="hsl(var(--bear))" strokeWidth="2" />
              <rect x={172} y={48} width={26} height={60} fill="hsl(var(--bear))" rx={2} />
              <line x1={275} x2={275} y1={118} y2={146} stroke="hsl(var(--warning))" strokeWidth="2" />
              <rect x={264} y={125} width={22} height={12} fill="hsl(var(--warning))" rx={2} />
              <line x1={365} x2={365} y1={48} y2={126} stroke="hsl(var(--bull))" strokeWidth="2" />
              <rect x={352} y={56} width={26} height={62} fill="hsl(var(--bull))" rx={2} />
              <line x1={165} x2={385} y1={78} y2={78} stroke="hsl(var(--accent))" strokeDasharray="3 3" />
              <text x={365} y={40} textAnchor="middle" fontSize="10.5" fontWeight="700" fill="hsl(var(--bull))">反攻阳柱深入阴线半位之上</text>
            </g>
          )}
        </svg>
      </div>
      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs text-secondary">
        <span className="font-semibold text-foreground">{info[tab].title}：</span>
        {info[tab].note}
      </p>
    </div>
  )
}

export function ReversalPatternDiagram() {
  const [tab, setTab] = useState<'w' | 'hs' | 'box'>('w')
  const texts = {
    w: '双底(W底)：右底高于或平于左底且不继续放量杀跌，放量突破中间高点“颈线”并回踩不破为有效反转确立。',
    hs: '头肩顶：左肩→创新高头部→反弹无量右肩，一旦跌破颈线往往打开对称向下空间，反抽颈线不过为最终离场位。',
    box: '箱体真突破 vs 假突破：有效突破应伴随显著放量且连续收盘站稳箱顶之上；无量脉冲次日立刻砸回箱体内部属于诱多。',
  }
  return (
    <div className="space-y-3">
      <TabRow
        value={tab}
        onChange={setTab}
        items={[
          { id: 'w', label: 'W底 (双底)' },
          { id: 'hs', label: '头肩顶' },
          { id: 'box', label: '箱体真假突破' },
        ]}
      />
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 600 185" className="w-full min-w-[440px] h-44 select-none" role="img" aria-label="反转结构形态图">
          {tab === 'w' && (
            <g>
              <line x1={60} x2={540} y1={84} y2={84} stroke="hsl(var(--accent))" strokeWidth="1.5" strokeDasharray="5 3" />
              <text x={542} y={88} fontSize="10" fill="hsl(var(--accent))">颈线</text>
              <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2.2" points="65,36 165,146 250,84 330,140 415,84 445,94 525,32" />
              <circle cx={165} cy={146} r={4} fill="hsl(var(--bear))" />
              <circle cx={330} cy={140} r={4} fill="hsl(var(--warning))" />
              <circle cx={415} cy={84} r={5} fill="hsl(var(--bull))" />
              <text x={165} y={165} textAnchor="middle" fontSize="10" fill="hsl(var(--fg-secondary))">左底</text>
              <text x={330} y={160} textAnchor="middle" fontSize="10" fill="hsl(var(--warning))">右底(略高)</text>
              <text x={415} y={70} textAnchor="middle" fontSize="10" fontWeight="700" fill="hsl(var(--bull))">放量突破颈线</text>
            </g>
          )}
          {tab === 'hs' && (
            <g>
              <line x1={60} x2={540} y1={115} y2={115} stroke="hsl(var(--accent))" strokeWidth="1.5" strokeDasharray="5 3" />
              <text x={542} y={118} fontSize="10" fill="hsl(var(--accent))">颈线</text>
              <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2.2" points="55,152 140,72 205,115 280,32 355,115 415,78 465,115 495,104 545,165" />
              <text x={140} y={62} textAnchor="middle" fontSize="10" fill="hsl(var(--fg-secondary))">左肩</text>
              <text x={280} y={22} textAnchor="middle" fontSize="10" fontWeight="700" fill="hsl(var(--bull))">头部(放巨量)</text>
              <text x={415} y={68} textAnchor="middle" fontSize="10" fill="hsl(var(--warning))">右肩(缩量无力)</text>
              <circle cx={465} cy={115} r={5} fill="hsl(var(--bear))" />
              <text x={470} y={134} fontSize="10" fontWeight="700" fill="hsl(var(--bear))">破颈线确认</text>
            </g>
          )}
          {tab === 'box' && (
            <g>
              <rect x={80} y={68} width={310} height={68} fill="hsl(var(--border) / 0.2)" stroke="hsl(var(--border))" />
              <line x1={80} x2={545} y1={68} y2={68} stroke="hsl(var(--accent))" strokeDasharray="4 3" />
              <polyline fill="none" stroke="hsl(var(--bear))" strokeWidth="1.8" strokeDasharray="3 2" points="295,95 330,52 365,108" />
              <text x={330} y={44} textAnchor="middle" fontSize="9.5" fill="hsl(var(--bear))">假突破(立刻跌回箱内)</text>
              <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="85,120 140,75 190,128 245,74 295,122 390,95 440,56 475,70 535,28" />
              <circle cx={475} cy={70} r={5} fill="hsl(var(--bull))" />
              <text x={475} y={90} textAnchor="middle" fontSize="10" fontWeight="700" fill="hsl(var(--bull))">回踩箱顶不破确认</text>
            </g>
          )}
        </svg>
      </div>
      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs text-secondary">{texts[tab]}</p>
    </div>
  )
}

export function VolumePriceDiagram() {
  const panels = [
    { title: '量增价升 (健康)', desc: '价升量阶梯放大，资金持续推进', pts: '10,70 35,58 60,44 85,26', bars: [12, 18, 26, 36], bull: true },
    { title: '放量滞涨 (警惕)', desc: '高位天量换手却难再涨，警惕派发', pts: '10,65 35,34 60,28 85,33', bars: [14, 24, 42, 38], bull: false },
    { title: '缩量回踩 (洗盘)', desc: '突破后缩量轻踩支撑，筹码锁定好', pts: '10,66 35,28 60,38 85,44', bars: [18, 36, 14, 9], bull: true },
    { title: '地量地价 (企稳)', desc: '阴跌至极度缩量，等待阳线点燃', pts: '10,25 35,44 60,58 85,62', bars: [34, 22, 11, 7], bull: false },
  ]
  return (
    <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
      {panels.map(p => (
        <div key={p.title} className="rounded-card border border-border bg-base/70 p-2.5">
          <div className="text-xs font-semibold text-foreground">{p.title}</div>
          <svg viewBox="0 0 100 120" className="my-1.5 h-24 w-full" role="img" aria-label={p.title}>
            <polyline fill="none" stroke={p.bull ? 'hsl(var(--bull))' : 'hsl(var(--warning))'} strokeWidth="2.2" points={p.pts} />
            <line x1={6} x2={94} y1={74} y2={74} stroke="hsl(var(--border))" />
            {p.bars.map((h, i) => (
              <rect
                key={i}
                x={12 + i * 22}
                y={116 - h}
                width={12}
                height={h}
                fill={i >= 2 && !p.bull && h > 30 ? 'hsl(var(--warning))' : p.bull ? 'hsl(var(--bull))' : 'hsl(var(--bear))'}
                opacity={0.85}
              />
            ))}
          </svg>
          <div className="text-[11px] leading-snug text-secondary">{p.desc}</div>
        </div>
      ))}
    </div>
  )
}

export function LimitBoardDiagram() {
  const [kind, setKind] = useState<'yizi' | 'tbar' | 'messy' | 'sky'>('tbar')
  const details = {
    yizi: { path: '20,24 380,24', label: '一字缩量涨停：全天封死无换手，开板当日往往剧烈分歧。' },
    tbar: { path: '20,24 95,24 125,58 155,46 185,24 380,24', label: 'T字换手板：开在一字后盘中开板充分换手洗去获利浮筹再稳稳回封，生命力常强于死一字。' },
    messy: { path: '20,56 75,24 120,24 150,52 210,24 235,62 290,24 320,44 380,24', label: '烂板高分歧：盘中反复开板放巨量换手；只有总龙头能烂板弱转强晋级，后排杂毛次日极易低开闷杀。' },
    sky: { path: '20,148 90,148 145,105 215,82 285,48 330,24 380,24', label: '地天板：从跌停附近(-10%/-20%)放天量强拉至涨停，代表情绪冰点极端逆转或强资金自救。' },
  }
  return (
    <div className="space-y-3">
      <TabRow
        value={kind}
        onChange={setKind}
        items={[
          { id: 'yizi', label: '一字板' },
          { id: 'tbar', label: 'T字换手板' },
          { id: 'messy', label: '烂板分歧' },
          { id: 'sky', label: '地天板' },
        ]}
      />
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 420 175" className="w-full min-w-[360px] h-40 select-none" role="img" aria-label="A股涨停板分时示意图">
          <line x1={20} x2={380} y1={24} y2={24} stroke="hsl(var(--bull) / 0.5)" strokeDasharray="3 3" />
          <text x={384} y={28} fontSize="9.5" fill="hsl(var(--bull))">涨停</text>
          <line x1={20} x2={380} y1={86} y2={86} stroke="hsl(var(--border))" strokeDasharray="3 3" />
          <text x={384} y={90} fontSize="9.5" fill="hsl(var(--fg-muted))">平盘</text>
          <line x1={20} x2={380} y1={148} y2={148} stroke="hsl(var(--bear) / 0.5)" strokeDasharray="3 3" />
          <text x={384} y={152} fontSize="9.5" fill="hsl(var(--bear))">跌停</text>
          <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.6" strokeLinejoin="round" points={details[kind].path} />
          <text x={20} y={168} fontSize="9" fill="hsl(var(--fg-muted))">09:30</text>
          <text x={200} y={168} textAnchor="middle" fontSize="9" fill="hsl(var(--fg-muted))">11:30 / 13:00</text>
          <text x={380} y={168} textAnchor="end" fontSize="9" fill="hsl(var(--fg-muted))">15:00</text>
        </svg>
      </div>
      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs text-secondary">{details[kind].label}</p>
    </div>
  )
}

export function AuctionTimelineDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-3">
      <div className="grid min-w-[460px] grid-cols-3 gap-2 text-xs">
        <div className="rounded-btn border border-warning/40 bg-warning/10 p-2.5">
          <div className="font-mono font-bold text-warning">09:15 - 09:20</div>
          <div className="mt-1 font-semibold text-foreground">可挂单、可撤单（试盘期）</div>
          <p className="mt-1 text-[11px] leading-relaxed text-secondary">常见高挂涨停板或跌停板诱导市场情绪，09:19:50 前常集中撤单，不可作为实盘成交依据。</p>
        </div>
        <div className="rounded-btn border border-bull/40 bg-bull/10 p-2.5">
          <div className="font-mono font-bold text-bull">09:20 - 09:25</div>
          <div className="mt-1 font-semibold text-foreground">只挂不撤（真实博弈期）</div>
          <p className="mt-1 text-[11px] leading-relaxed text-secondary">所有委托锁死至 09:25 搓合。价格稳定攀升且匹配量递增，才是真资金抢筹与“弱转强”信号。</p>
        </div>
        <div className="rounded-btn border border-accent/40 bg-accent/10 p-2.5">
          <div className="font-mono font-bold text-accent">09:25 → 09:30</div>
          <div className="mt-1 font-semibold text-foreground">开盘价定型与连续竞价</div>
          <p className="mt-1 text-[11px] leading-relaxed text-secondary">09:25 按最大成交量原则搓合开盘价，核对竞价涨幅与竞价成交额/前日比值，预防无量虚高杀跌。</p>
        </div>
      </div>
    </div>
  )
}

export function GapsSupportDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 185" className="w-full min-w-[440px] h-44 select-none" role="img" aria-label="三类缺口与支撑阻力互换图">
        <line x1={30} x2={570} y1={118} y2={118} stroke="hsl(var(--accent))" strokeDasharray="4 3" />
        <text x={32} y={112} fontSize="9.5" fill="hsl(var(--accent))">原平台阻力 → 突破后变为强支撑</text>
        <polyline fill="none" stroke="hsl(var(--fg-secondary))" strokeWidth="1.8" points="35,142 80,120 120,145 170,120" />
        {/* Breakout gap */}
        <rect x={182} y={92} width={14} height={24} fill="hsl(var(--bull) / 0.25)" stroke="hsl(var(--bull))" strokeDasharray="2 2" />
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="196,92 225,84 250,115 295,88" />
        <text x={190} y={84} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="hsl(var(--bull))">突破缺口</text>
        {/* Continuation gap */}
        <rect x={312} y={64} width={14} height={20} fill="hsl(var(--accent) / 0.25)" stroke="hsl(var(--accent))" strokeDasharray="2 2" />
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="326,64 385,48" />
        <text x={320} y={56} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="hsl(var(--accent))">中继缺口</text>
        {/* Exhaustion gap */}
        <rect x={402} y={24} width={14} height={18} fill="hsl(var(--warning) / 0.25)" stroke="hsl(var(--warning))" strokeDasharray="2 2" />
        <polyline fill="none" stroke="hsl(var(--warning))" strokeWidth="2.2" points="416,24 445,22 480,62 540,78" />
        <text x={450} y={16} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="hsl(var(--warning))">竭尽缺口(迅速回补见顶)</text>
      </svg>
    </div>
  )
}

export function MacdDivergenceDiagram() {
  const [mode, setMode] = useState<'top' | 'bottom'>('top')
  return (
    <div className="space-y-3">
      <TabRow
        value={mode}
        onChange={setMode}
        items={[
          { id: 'top', label: '顶背离 (上涨衰竭)' },
          { id: 'bottom', label: '底背离 (下跌衰竭)' },
        ]}
      />
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 600 205" className="w-full min-w-[440px] h-48 select-none" role="img" aria-label="MACD背离对照">
          {mode === 'top' ? (
            <g>
              <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="40,105 140,48 240,80 370,28 480,75" />
              <line x1={140} y1={48} x2={370} y2={28} stroke="hsl(var(--warning))" strokeDasharray="4 3" />
              <text x={255} y={28} textAnchor="middle" fontSize="10" fill="hsl(var(--warning))">股价峰抬高 (+新高)</text>
              <line x1={30} x2={570} y1={145} y2={145} stroke="hsl(var(--border))" />
              {[100, 118, 136, 154, 172].map((x, i) => {
                const h = [16, 30, 38, 28, 14][i]
                return <rect key={x} x={x} y={145 - h} width={10} height={h} fill="hsl(var(--bull))" />
              })}
              {[320, 338, 356, 374, 392].map((x, i) => {
                const h = [10, 18, 20, 12, 6][i]
                return <rect key={x} x={x} y={145 - h} width={10} height={h} fill="hsl(var(--bull))" opacity={0.75} />
              })}
              <text x={360} y={178} textAnchor="middle" fontSize="10" fill="hsl(var(--warning))">红柱高度与面积显著萎缩（顶背离警报）</text>
            </g>
          ) : (
            <g>
              <polyline fill="none" stroke="hsl(var(--bear))" strokeWidth="2.2" points="40,30 145,92 245,58 370,112 490,62" />
              <line x1={145} y1={92} x2={370} y2={112} stroke="hsl(var(--accent))" strokeDasharray="4 3" />
              <text x={255} y={118} textAnchor="middle" fontSize="10" fill="hsl(var(--accent))">股价谷走低 (-新低)</text>
              <line x1={30} x2={570} y1={142} y2={142} stroke="hsl(var(--border))" />
              {[100, 118, 136, 154, 172].map((x, i) => {
                const h = [18, 32, 40, 28, 14][i]
                return <rect key={x} x={x} y={142} width={10} height={h} fill="hsl(var(--bear))" />
              })}
              {[320, 338, 356, 374, 392].map((x, i) => {
                const h = [10, 18, 20, 11, 5][i]
                return <rect key={x} x={x} y={142} width={10} height={h} fill="hsl(var(--bear))" opacity={0.75} />
              })}
              <text x={360} y={196} textAnchor="middle" fontSize="10" fill="hsl(var(--accent))">绿柱面积萎缩 → 空头动能衰减（底背离）</text>
            </g>
          )}
        </svg>
      </div>
    </div>
  )
}

export function OscillatorDullDiagram() {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-accent">震荡箱体：超买超卖高准确率</div>
        <svg viewBox="0 0 260 155" className="my-1.5 h-36 w-full" role="img" aria-label="震荡市摆动指标有效">
          <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2" points="15,52 55,26 95,58 135,24 175,60 220,25" />
          <line x1={10} x2={250} y1={85} y2={85} stroke="hsl(var(--border))" />
          <line x1={10} x2={250} y1={102} y2={102} stroke="hsl(var(--bull) / 0.5)" strokeDasharray="3 2" />
          <line x1={10} x2={250} y1={138} y2={138} stroke="hsl(var(--bear) / 0.5)" strokeDasharray="3 2" />
          <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="1.8" points="15,128 55,100 95,136 135,98 175,140 220,101" />
          <text x={245} y={100} textAnchor="end" fontSize="9" fill="hsl(var(--bull))">RSI 70/80</text>
          <text x={245} y={147} textAnchor="end" fontSize="9" fill="hsl(var(--bear))">RSI 20/30</text>
        </svg>
      </div>
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-warning">强单边主升：指标高位钝化陷阱</div>
        <svg viewBox="0 0 260 155" className="my-1.5 h-36 w-full" role="img" aria-label="强单边市RSI高位钝化">
          <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="15,72 60,55 110,42 160,26 235,12" />
          <line x1={10} x2={250} y1={85} y2={85} stroke="hsl(var(--border))" />
          <line x1={10} x2={250} y1={106} y2={106} stroke="hsl(var(--bull) / 0.5)" strokeDasharray="3 2" />
          <polyline fill="none" stroke="hsl(var(--warning))" strokeWidth="2" points="15,132 55,103 95,97 145,95 235,93" />
          <circle cx={55} cy={103} r={4} fill="hsl(var(--bear))" />
          <text x={60} y={122} fontSize="9.5" fill="hsl(var(--warning))">若按RSI&gt;75卖出则卖飞整段主升!</text>
        </svg>
      </div>
    </div>
  )
}

export function ChipDistributionDiagram() {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-bull">低位单峰密集（轻装突破结构）</div>
        <svg viewBox="0 0 260 140" className="my-1.5 h-32 w-full" role="img" aria-label="低位单峰筹码密集">
          {[32, 42, 52, 62, 72, 82, 92, 102, 112].map((y, idx) => {
            const w = [8, 14, 24, 38, 120, 158, 110, 42, 18][idx]
            return <rect key={y} x={20} y={y} width={w} height={6} rx={2} fill={idx >= 4 && idx <= 6 ? 'hsl(var(--bull))' : 'hsl(var(--fg-muted) / 0.5)'} />
          })}
          <text x={186} y={96} fontSize="9.5" fill="hsl(var(--bull))">主力低位单峰</text>
          <text x={32} y={24} fontSize="9.5" fill="hsl(var(--fg-muted))">上方套牢抛压几乎清空</text>
        </svg>
      </div>
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-warning">高位双峰/上移派发（阻力重重）</div>
        <svg viewBox="0 0 260 140" className="my-1.5 h-32 w-full" role="img" aria-label="高位套牢筹码峰">
          {[32, 42, 52, 62, 72, 82, 92, 102, 112].map((y, idx) => {
            const w = [110, 148, 86, 22, 18, 28, 42, 24, 12][idx]
            return <rect key={y} x={20} y={y} width={w} height={6} rx={2} fill={idx <= 2 ? 'hsl(var(--accent))' : 'hsl(var(--fg-muted) / 0.5)'} />
          })}
          <text x={174} y={48} fontSize="9.5" fill="hsl(var(--accent))">高位密集套牢盘</text>
          <text x={135} y={108} fontSize="9.5" fill="hsl(var(--fg-muted))">底部获利峰已派发转移</text>
        </svg>
      </div>
    </div>
  )
}

export function AtrStopDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 175" className="w-full min-w-[440px] h-40 select-none" role="img" aria-label="ATR吊灯止损轨">
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="35,142 95,112 140,124 210,78 265,92 340,42 395,60 445,35 510,82" />
        <polyline fill="none" stroke="hsl(var(--accent))" strokeWidth="2" strokeDasharray="4 3" points="35,158 95,134 140,134 210,104 265,104 340,68 395,68 445,60 510,60" />
        <circle cx={484} cy={60} r={5} fill="hsl(var(--bear))" />
        <text x={492} y={56} fontSize="10" fontWeight="700" fill="hsl(var(--bear))">跌破 2.5×ATR 止盈离场</text>
        <text x={210} y={122} fontSize="9.5" fill="hsl(var(--accent))">吊灯止损线：只上移不回撤</text>
      </svg>
    </div>
  )
}

export function WyckoffCycleDiagram() {
  const [phase, setPhase] = useState<'sc' | 'spring' | 'sos' | 'utad'>('spring')
  const map = {
    sc: 'SC 恐慌抛售：下跌末段放巨量长阴砸出最低点，主动抄底大资金开始接盘吸收恐慌供应。',
    spring: 'Spring 弹簧效应：箱体缩量盘整末期短暂击穿箱底引发最后一批止损盘出局，随即快速拉回箱内。',
    sos: 'SOS 强势信号 + LPS：放量阳线正式跃出吸筹箱体上沿，缩量回踩箱顶不破（LPS）后展开主升。',
    utad: 'UTAD 派发上冲回落：高位箱体虚假突破前高诱多并放巨量滞涨回落箱内，主力派发尾声警报。',
  }
  return (
    <div className="space-y-3">
      <TabRow
        value={phase}
        onChange={setPhase}
        items={[
          { id: 'sc', label: 'SC 恐慌止跌' },
          { id: 'spring', label: 'Spring 弹簧洗盘' },
          { id: 'sos', label: 'SOS 放量突破' },
          { id: 'utad', label: 'UTAD 高位派发' },
        ]}
      />
      <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
        <svg viewBox="0 0 600 185" className="w-full min-w-[440px] h-44 select-none" role="img" aria-label="威科夫循环周期">
          <rect x={60} y={102} width={185} height={42} fill="hsl(var(--accent) / 0.1)" stroke="hsl(var(--accent) / 0.5)" strokeDasharray="3 2" />
          <text x={152} y={115} textAnchor="middle" fontSize="9.5" fill="hsl(var(--accent))">底部吸筹箱体</text>
          <rect x={340} y={34} width={160} height={38} fill="hsl(var(--warning) / 0.1)" stroke="hsl(var(--warning) / 0.5)" strokeDasharray="3 2" />
          <text x={420} y={46} textAnchor="middle" fontSize="9.5" fill="hsl(var(--warning))">高位派发箱体</text>
          <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2.1" points="25,65 65,146 105,104 145,140 185,106 212,158 245,94 275,104 340,42 385,70 425,34 455,20 485,74 565,150" />
          <circle cx={65} cy={146} r={phase === 'sc' ? 6 : 4} fill="hsl(var(--bear))" />
          <circle cx={212} cy={158} r={phase === 'spring' ? 6 : 4} fill="hsl(var(--bull))" />
          <circle cx={245} cy={94} r={phase === 'sos' ? 6 : 4} fill="hsl(var(--accent))" />
          <circle cx={455} cy={20} r={phase === 'utad' ? 6 : 4} fill="hsl(var(--warning))" />
          <text x={65} y={168} textAnchor="middle" fontSize="9.5" fill="hsl(var(--bear))">SC</text>
          <text x={212} y={175} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="hsl(var(--bull))">Spring</text>
          <text x={248} y={85} fontSize="9.5" fontWeight="700" fill="hsl(var(--accent))">SOS/LPS</text>
          <text x={455} y={14} textAnchor="middle" fontSize="9.5" fontWeight="700" fill="hsl(var(--warning))">UTAD</text>
        </svg>
      </div>
      <p className="rounded-btn border border-border/80 bg-elevated/60 px-3 py-2 text-xs text-secondary">{map[phase]}</p>
    </div>
  )
}

export function ElliottWaveDiagram() {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 185" className="w-full min-w-[440px] h-44 select-none" role="img" aria-label="艾略特八浪结构">
        <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="35,152 95,112 135,134 255,34 305,74 370,22" />
        <polyline fill="none" stroke="hsl(var(--bear))" strokeWidth="2.2" strokeDasharray="5 3" points="370,22 435,84 480,52 555,118" />
        {[
          { x: 95, y: 102, l: '1浪', c: 'hsl(var(--bull))' },
          { x: 135, y: 149, l: '2浪(不破起点)', c: 'hsl(var(--fg-secondary))' },
          { x: 255, y: 24, l: '3浪(最为主升)', c: 'hsl(var(--bull))' },
          { x: 305, y: 89, l: '4浪(不进1浪高点)', c: 'hsl(var(--fg-secondary))' },
          { x: 370, y: 14, l: '5浪', c: 'hsl(var(--warning))' },
          { x: 435, y: 99, l: 'A浪', c: 'hsl(var(--bear))' },
          { x: 480, y: 42, l: 'B浪反弹', c: 'hsl(var(--bear))' },
          { x: 555, y: 133, l: 'C浪主跌', c: 'hsl(var(--bear))' },
        ].map(pt => (
          <text key={pt.l} x={pt.x} y={pt.y} textAnchor="middle" fontSize="9.5" fontWeight="700" fill={pt.c}>{pt.l}</text>
        ))}
        <line x1={35} x2={340} y1={112} y2={112} stroke="hsl(var(--accent) / 0.5)" strokeDasharray="3 3" />
      </svg>
    </div>
  )
}

export function ValuationMatrixDiagram() {
  const rows = [
    { type: '高成长科技/消费', metric: 'PEG / 预期增速 / PS', trap: '业绩增速一旦下台阶迎来戴维斯双杀', ok: 'PEG <= 1 且景气加速确认' },
    { type: '成熟现金牛白马', metric: 'PE(TTM) / 股息率 / ROE', trap: '商业模式老化变成高股息假象', ok: 'ROE 稳健 >15% 且自由现金流充沛' },
    { type: '强周期(有色/航运/化工)', metric: 'PB 分位 / 产品供需库存', trap: '低 PE (4x) 往往恰好对应景气最高峰!', ok: '全行业亏损高 PE + 低 PB 底部布局' },
  ]
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[460px] text-left text-xs border border-border rounded-card overflow-hidden">
        <thead className="bg-elevated text-secondary">
          <tr>
            <th className="px-3 py-2 font-medium">资产类别</th>
            <th className="px-3 py-2 font-medium">核心估值锚</th>
            <th className="px-3 py-2 font-medium">安全击球区</th>
            <th className="px-3 py-2 font-medium">常见学术陷阱</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border bg-base/50">
          {rows.map(r => (
            <tr key={r.type}>
              <td className="px-3 py-2 font-semibold text-foreground">{r.type}</td>
              <td className="px-3 py-2 font-mono text-accent">{r.metric}</td>
              <td className="px-3 py-2 text-secondary">{r.ok}</td>
              <td className="px-3 py-2 text-warning">{r.trap}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function EmotionCycleDiagram() {
  const stages = [
    { x: 50, y: 138, label: '1.冰点', note: '亏钱极致 / 赔率渐高', c: 'hsl(var(--bear))' },
    { x: 145, y: 102, label: '2.启动', note: '新主线破冰首连板', c: 'hsl(var(--accent))' },
    { x: 255, y: 58, label: '3.发酵', note: '中军跟进梯队成型', c: 'hsl(var(--bull))' },
    { x: 355, y: 26, label: '4.高潮', note: '一致性极强 / 防次日分歧', c: 'hsl(var(--bull))' },
    { x: 450, y: 74, label: '5.分歧', note: '去弱留强 / 炸板骤升', c: 'hsl(var(--warning))' },
    { x: 545, y: 132, label: '6.退潮', note: '后排核按钮 / 空仓防守', c: 'hsl(var(--bear))' },
  ]
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-base/70 p-2">
      <svg viewBox="0 0 600 180" className="w-full min-w-[460px] h-44 select-none" role="img" aria-label="A股情绪周期波形">
        <path
          d="M 50 138 C 100 130, 115 110, 145 102 C 195 88, 220 72, 255 58 C 305 38, 325 26, 355 26 C 395 26, 420 48, 450 74 C 485 106, 510 124, 545 132"
          fill="none"
          stroke="hsl(var(--accent))"
          strokeWidth="2.4"
        />
        {stages.map(s => (
          <g key={s.label}>
            <circle cx={s.x} cy={s.y} r={5} fill={s.c} stroke="hsl(var(--surface))" strokeWidth="1.5" />
            <text x={s.x} y={s.y - 11} textAnchor="middle" fontSize="10" fontWeight="700" fill={s.c}>{s.label}</text>
            <text x={s.x} y={s.y + 18} textAnchor="middle" fontSize="8.5" fill="hsl(var(--fg-secondary))">{s.note}</text>
          </g>
        ))}
      </svg>
    </div>
  )
}

export function TrendVsMeanDiagram() {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-bull">右侧趋势跟踪：买在突破确认后</div>
        <svg viewBox="0 0 260 135" className="my-1.5 h-32 w-full" role="img" aria-label="右侧趋势跟踪买点">
          <line x1={15} x2={245} y1={74} y2={74} stroke="hsl(var(--accent))" strokeDasharray="4 3" />
          <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2" points="20,96 55,78 90,104 125,76 155,58 190,42 238,20" />
          <circle cx={136} cy={69} r={5} fill="hsl(var(--bull))" />
          <text x={146} y={70} fontSize="9.5" fill="hsl(var(--bull))">突破买点(损在前低下方)</text>
        </svg>
      </div>
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-accent">均值回归低吸：买在强结构急跌恐慌处</div>
        <svg viewBox="0 0 260 135" className="my-1.5 h-32 w-full" role="img" aria-label="均值回归低吸买点">
          <line x1={15} x2={245} y1={72} y2={48} stroke="hsl(var(--accent))" strokeDasharray="4 3" />
          <polyline fill="none" stroke="hsl(var(--fg-primary))" strokeWidth="2" points="20,104 65,45 100,66 138,34 166,58 230,22" />
          <circle cx={166} cy={58} r={5} fill="hsl(var(--accent))" />
          <text x={150} y={84} textAnchor="middle" fontSize="9.5" fill="hsl(var(--accent))">首阴缩量回踩支撑低吸</text>
        </svg>
      </div>
    </div>
  )
}

export function DipReversionDiagram() {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-bull">真·主升缩量首阴（前强+支撑承接）</div>
        <svg viewBox="0 0 260 135" className="my-1.5 h-32 w-full" role="img" aria-label="健康首阴回踩">
          <polyline fill="none" stroke="hsl(var(--bull))" strokeWidth="2.2" points="20,110 55,88 95,52 135,28 168,54 225,18" />
          <line x1={20} x2={240} y1={98} y2={38} stroke="hsl(var(--accent))" strokeDasharray="3 3" />
          <circle cx={168} cy={54} r={5} fill="hsl(var(--accent))" />
          <text x={165} y={74} textAnchor="middle" fontSize="9.5" fill="hsl(var(--accent))">缩量守住MA5/10斜率</text>
        </svg>
      </div>
      <div className="rounded-card border border-border bg-base/70 p-2.5">
        <div className="text-xs font-semibold text-bear">伪·下降破位接飞刀（连续破支撑）</div>
        <svg viewBox="0 0 260 135" className="my-1.5 h-32 w-full" role="img" aria-label="下降通道接飞刀">
          <line x1={20} x2={240} y1={42} y2={95} stroke="hsl(var(--bear))" strokeDasharray="3 3" />
          <polyline fill="none" stroke="hsl(var(--bear))" strokeWidth="2.2" points="20,25 65,68 100,56 145,98 180,86 230,124" />
          <circle cx={145} cy={98} r={5} fill="hsl(var(--warning))" />
          <text x={145} y={118} textAnchor="middle" fontSize="9.5" fill="hsl(var(--bear))">逆均线向下连续套牢!</text>
        </svg>
      </div>
    </div>
  )
}
