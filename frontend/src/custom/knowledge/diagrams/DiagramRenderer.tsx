import { RichInline } from '../RichInline'
import type { DiagramId } from '../types'
import { ChanBuySellDiagram, ChanStepperDiagram } from './ChanDiagrams'
import { InteractiveBollDiagram, InteractiveMaDiagram, KellyCalculatorDiagram } from './InteractiveIndicators'
import {
  DcfCalculatorDiagram,
  EfficientFrontierDiagram,
  ErpCalculatorDiagram,
  IchimokuCloudDiagram,
  LiquidityTransmissionDiagram,
  M1M2ScissorsDiagram,
  MerrillClockDiagram,
  MultiTimeframeDiagram,
  OptionPayoffDiagram,
  ThreeBottomsDiagram,
  YieldCurveDiagram,
} from './MacroFinanceDiagrams'
import {
  AtrStopDiagram,
  AuctionTimelineDiagram,
  CandlestickPatternDiagram,
  ChipDistributionDiagram,
  DipReversionDiagram,
  ElliottWaveDiagram,
  EmotionCycleDiagram,
  GapsSupportDiagram,
  LimitBoardDiagram,
  MacdDivergenceDiagram,
  OscillatorDullDiagram,
  ReversalPatternDiagram,
  TrendVsMeanDiagram,
  ValuationMatrixDiagram,
  VolumePriceDiagram,
  WyckoffCycleDiagram,
} from './SchematicDiagrams'

function renderDiagramBody(id: DiagramId) {
  switch (id) {
    case 'chan-steps': return <ChanStepperDiagram />
    case 'chan-buysell': return <ChanBuySellDiagram />
    case 'ma-interactive': return <InteractiveMaDiagram />
    case 'boll-interactive': return <InteractiveBollDiagram />
    case 'kelly-calculator': return <KellyCalculatorDiagram />
    case 'candle-patterns': return <CandlestickPatternDiagram />
    case 'reversal-patterns': return <ReversalPatternDiagram />
    case 'volume-price': return <VolumePriceDiagram />
    case 'limit-boards': return <LimitBoardDiagram />
    case 'auction-timeline': return <AuctionTimelineDiagram />
    case 'gaps-support': return <GapsSupportDiagram />
    case 'macd-divergence': return <MacdDivergenceDiagram />
    case 'oscillator-dull': return <OscillatorDullDiagram />
    case 'chip-distribution': return <ChipDistributionDiagram />
    case 'atr-stop': return <AtrStopDiagram />
    case 'wyckoff-cycle': return <WyckoffCycleDiagram />
    case 'elliott-wave': return <ElliottWaveDiagram />
    case 'valuation-matrix': return <ValuationMatrixDiagram />
    case 'emotion-cycle': return <EmotionCycleDiagram />
    case 'trend-vs-mean': return <TrendVsMeanDiagram />
    case 'dip-reversion': return <DipReversionDiagram />
    case 'multi-timeframe': return <MultiTimeframeDiagram />
    case 'ichimoku-cloud': return <IchimokuCloudDiagram />
    case 'merrill-clock': return <MerrillClockDiagram />
    case 'm1-m2-scissors': return <M1M2ScissorsDiagram />
    case 'liquidity-transmission': return <LiquidityTransmissionDiagram />
    case 'three-bottoms': return <ThreeBottomsDiagram />
    case 'dcf-calculator': return <DcfCalculatorDiagram />
    case 'erp-calculator': return <ErpCalculatorDiagram />
    case 'efficient-frontier': return <EfficientFrontierDiagram />
    case 'yield-curve': return <YieldCurveDiagram />
    case 'option-payoff': return <OptionPayoffDiagram />
  }
}

export function DiagramRenderer({
  id,
  title,
  caption,
}: {
  id: DiagramId
  title: string
  caption: string
}) {
  return (
    <section className="rounded-card border border-border bg-surface p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-foreground">{title}</h3>
        <span className="rounded-btn bg-accent/10 px-2 py-0.5 text-[11px] font-medium text-accent">
          交互图解
        </span>
      </div>
      {renderDiagramBody(id)}
      <p className="text-[11px] leading-relaxed text-muted"><RichInline text={caption} /></p>
    </section>
  )
}
