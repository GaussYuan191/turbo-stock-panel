export const PET_PRIORITY = { manual: 120, extreme: 90, market: 45, ambient: 15 } as const
export const EXTREME_COOLDOWN = 5 * 60_000
export const QUOTE_COOLDOWN = 10 * 60_000
export const CLOSE_SETTLE_MS = 60_000

const shanghaiClock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export function shanghaiTime(now: number) {
  return shanghaiClock.format(now)
}

export function gardenSession(now: number, tradingDay?: boolean | null) {
  if (tradingDay === false) return 'closed'
  if (tradingDay !== true) return 'unknown'
  const time = shanghaiTime(now)
  if (time < '09:15' || time >= '15:00') return 'closed'
  if (time < '09:25') return 'auction'
  if (time < '09:30') return 'opening'
  if (time >= '11:30' && time < '13:00') return 'lunch'
  if (time >= '14:57') return 'closing_auction'
  if (time < '09:35' || time >= '14:45') return 'watching'
  return 'continuous'
}

export function gardenTrading(session: ReturnType<typeof gardenSession>) {
  return session === 'watching' || session === 'continuous' || session === 'closing_auction'
}
