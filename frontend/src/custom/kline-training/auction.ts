import type { TrainingBar } from './api'

export interface AuctionTick {
  hhmm: string
  hhmmss: string
  phase: 'cancelable' | 'locked'
  price: number
  pct: number
  matchedLots: number
  unmatchedLots: number
  side: 'buy' | 'sell' | 'balanced'
  unmatchedSide: 'buy' | 'sell'
}

export interface CallAuctionScenario {
  dayNum: number
  prevClose: number
  finalOpen: number
  gapPct: number
  scriptLabel: string
  scriptHint: string
  ticks: AuctionTick[]
}

// 41 stamps at 15-second intervals from 09:15:00 to 09:25:00
// index 0 = 09:15:00, index 20 = 09:20:00 (first locked tick), index 40 = 09:25:00
const AUCTION_TOTAL_TICKS = 41
const AUCTION_LOCK_IDX = 20

function formatAuctionStamp(idx: number): { hhmm: string; hhmmss: string } {
  const totalSec = idx * 15
  const min = 15 + Math.floor(totalSec / 60)
  const sec = totalSec % 60
  const mm = String(min).padStart(2, '0')
  const ss = String(sec).padStart(2, '0')
  return { hhmm: `09:${mm}`, hhmmss: `09:${mm}:${ss}` }
}

function makeSeededRand(seed: number) {
  let s = (seed | 0) >>> 0
  return () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = Math.imul(s ^ (s >>> 15), s | 1)
    t = (t ^ (t + Math.imul(t ^ (t >>> 7), t | 61))) >>> 0
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/**
 * Scheme 2 (Free Call-Auction Drill):
 * Anchors strictly to real `prevClose` and real `nextBar.open` (the actual 09:25 match price),
 * synthesizing 41 dense 15s stepped-plateau ticks (09:15:00-09:25:00) matching A-share brokerage style.
 */
export function buildCallAuctionScenario(
  prevClose: number,
  nextBar: TrainingBar,
  dayNum: number,
  seed = 1001,
): CallAuctionScenario {
  const safePrev = prevClose > 0 ? prevClose : Math.max(0.01, nextBar.open)
  const finalOpen = nextBar.open > 0 ? nextBar.open : safePrev
  const gapPct = ((finalOpen - safePrev) / safePrev) * 100
  const rand = makeSeededRand(seed + dayNum * 131 + Math.round(finalOpen * 100))

  const lu = nextBar.limit_up ?? safePrev * 1.1
  const ld = nextBar.limit_down ?? safePrev * 0.9
  const clampP = (p: number) => Math.min(lu, Math.max(ld, Math.round(p * 100) / 100))

  let scriptLabel = '平开缩量蓄势'
  let scriptHint = '09:15-09:20 挂单清淡，09:20 后买卖平衡阶梯收敛至真实开盘价。'
  let trialBias = 0.0
  if (gapPct >= 2.5) {
    scriptLabel = '强势抢筹上移'
    scriptHint = '资金在 09:20 不可撤单后持续加码托单，竞价价稳步抬升并放量定盘。'
    trialBias = 0.014
  } else if (gapPct >= 0.8) {
    scriptLabel = rand() > 0.45 ? '高开试盘回落' : '急杀撤单反拉'
    scriptHint =
      scriptLabel === '高开试盘回落'
        ? '09:15-09:20 高位试盘挂单较多，09:20 撤单后阶梯回落至真实开盘价。'
        : '09:15-09:20 试探性低开压盘，09:20 后撤单迅速拉升定盘。'
    trialBias = scriptLabel === '高开试盘回落' ? 0.015 : -0.014
  } else if (gapPct <= -2.0) {
    scriptLabel = '低开恐慌承接'
    scriptHint = '早盘抛压较重，关注 09:20 后下方承接量放大、未匹卖量是否收窄。'
    trialBias = -0.016
  } else if (gapPct <= -0.6) {
    scriptLabel = '水下弱势修复'
    scriptHint = '早段虚挂卖单压低匹配价，09:20 后抛压略有缓和。'
    trialBias = -0.01
  }

  const baseLots = Math.max(120, Math.round((nextBar.volume || 50_000) / 450))
  const ticks: AuctionTick[] = []

  // Stepped-plateau price state (holds price for 2-4 ticks like Tonghuashun/TDX)
  let heldPrice = clampP(safePrev * (1 + trialBias * 0.45))
  let holdLeft = 3

  for (let i = 0; i < AUCTION_TOTAL_TICKS; i++) {
    const { hhmm, hhmmss } = formatAuctionStamp(i)
    const phase: 'cancelable' | 'locked' = i < AUCTION_LOCK_IDX ? 'cancelable' : 'locked'
    let price: number

    if (i === AUCTION_TOTAL_TICKS - 1) {
      price = finalOpen
    } else if (i === 0) {
      price = heldPrice
      holdLeft = 2 + Math.floor(rand() * 3)
    } else {
      holdLeft -= 1
      if (holdLeft <= 0) {
        if (phase === 'cancelable') {
          const t = i / (AUCTION_LOCK_IDX - 1)
          const jitter = (rand() - 0.5) * 0.012
          const target = safePrev * (1 + trialBias * (1 - t * 0.35) + jitter)
          heldPrice = clampP(heldPrice + (target - heldPrice) * 0.72)
          holdLeft = 2 + Math.floor(rand() * 3) // 2-4 tick plateaus
        } else {
          // 09:20:00-09:24:45: monotonic convergence to finalOpen
          const k = (i - AUCTION_LOCK_IDX + 1) / (AUCTION_TOTAL_TICKS - AUCTION_LOCK_IDX)
          const stepPull = 0.28 + k * 0.55
          const microNoise = (rand() - 0.5) * 0.0025 * (1 - k)
          const candidate = heldPrice + (finalOpen - heldPrice) * stepPull + safePrev * microNoise
          heldPrice = clampP(candidate)
          // Shorter plateaus near 09:25 as orders flood in
          holdLeft = i >= 34 ? 1 : 2 + Math.floor(rand() * 2)
        }
      }
      price = heldPrice
    }

    const pct = ((price - safePrev) / safePrev) * 100
    const progress = i / (AUCTION_TOTAL_TICKS - 1)
    const endRamp = i >= 34 ? Math.pow((i - 33) / 7, 1.45) * 1.15 : 0
    const volCurve =
      phase === 'cancelable'
        ? 0.14 + progress * 0.36
        : 0.38 + ((i - AUCTION_LOCK_IDX) / 20) * 0.65 + endRamp
    const matchedLots = Math.max(8, Math.round(baseLots * volCurve * (0.86 + rand() * 0.28)))

    const unmatchedFactor =
      i === AUCTION_TOTAL_TICKS - 1
        ? 0.1
        : phase === 'cancelable'
          ? 0.85 - progress * 0.25
          : Math.max(0.14, 0.52 - ((i - AUCTION_LOCK_IDX) / 20) * 0.38)
    const unmatchedLots = Math.max(
      6,
      Math.round(matchedLots * unmatchedFactor * (0.72 + rand() * 0.56)),
    )

    const diffRatio = price - safePrev
    const side: AuctionTick['side'] =
      diffRatio > safePrev * 0.002 ? 'buy' : diffRatio < -safePrev * 0.002 ? 'sell' : 'balanced'
    const unmatchedSide: 'buy' | 'sell' =
      diffRatio > safePrev * 0.001
        ? 'buy'
        : diffRatio < -safePrev * 0.001
          ? 'sell'
          : finalOpen >= safePrev
            ? 'buy'
            : 'sell'

    ticks.push({
      hhmm,
      hhmmss,
      phase,
      price,
      pct,
      matchedLots,
      unmatchedLots,
      side,
      unmatchedSide,
    })
  }

  return {
    dayNum,
    prevClose: safePrev,
    finalOpen,
    gapPct,
    scriptLabel,
    scriptHint,
    ticks,
  }
}
