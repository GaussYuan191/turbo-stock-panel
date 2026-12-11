import type { IntradayMonitorSignal, WatchlistQuote } from '@/lib/api'
import { GARDEN_REACTIONS, isGardenReaction, type GardenReaction } from '@/lib/desktopPetReactions'
import { cnToday } from '@/lib/kline'
import { advanceQuoteFreshness } from '@/lib/quote-freshness'
import { MONITOR_ALERT_MAX_AGE_MS, type PetManifest, type PetSignal } from './contracts'
import { shanghaiTime } from './marketSession'

export function gardenReaction(manifest: PetManifest | undefined, slot: unknown) {
  return manifest?.id === 'tsp-garden-panda' && isGardenReaction(slot) && manifest.actions[slot]
    ? GARDEN_REACTIONS[slot] : undefined
}

export function withGardenReaction(event: PetSignal, manifest: PetManifest | undefined, slot: GardenReaction): PetSignal {
  const reaction = gardenReaction(manifest, slot)
  if (!reaction || !event.decision.bubble) return event
  return {
    ...event,
    decision: { ...event.decision, sequence: [slot], bubble: { ...event.decision.bubble, speech: reaction.line } },
  }
}

export function gardenMonitorReaction(signal: IntradayMonitorSignal, quote?: WatchlistQuote): GardenReaction | undefined {
  const configured = signal.parameters?.pet_reaction
  if (isGardenReaction(configured)) return configured
  if (signal.metric === 'rapid_fall') return 'garden_dive'
  if (signal.metric !== 'rapid_rise' && signal.metric !== 'rebound') return

  const stamp = Date.parse(signal.signal_time)
  const anchor = Date.parse(signal.anchor_time)
  if (quote?.asset_type === 'stock' && quote.price != null && quote.change_amount != null &&
    Number.isFinite(stamp) && Number.isFinite(anchor) && anchor <= stamp &&
    shanghaiTime(anchor) >= '14:45' && shanghaiTime(stamp) <= '14:57' &&
    cnToday(new Date(anchor)) === cnToday(new Date(stamp))) {
    const freshness = quote.quote_freshness
    const quoteTime = freshness.quote_ts
    const previousClose = quote.price - quote.change_amount
    if (quoteTime != null && Math.abs(stamp - quoteTime) <= MONITOR_ALERT_MAX_AGE_MS &&
      freshness.data_date === cnToday(new Date(stamp)) &&
      advanceQuoteFreshness(freshness, Math.max(0, stamp - freshness.checked_at)).state === 'live' &&
      Number.isFinite(previousClose) && previousClose > 0 && signal.anchor_price != null &&
      signal.anchor_price <= previousClose && signal.price > previousClose) return 'garden_late_red'
  }
  if (signal.metric === 'rebound') return 'garden_v_rebound'
}
