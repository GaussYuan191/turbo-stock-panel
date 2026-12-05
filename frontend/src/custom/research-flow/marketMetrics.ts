export const minuteOf = (stamp: string) => Number(stamp.slice(0, 2)) * 60 + Number(stamp.slice(3, 5))
const sameHalf = (left: number, right: number) => (left < 13 * 60) === (right < 13 * 60)

export function rollingReturn(times: string[], curve: (number | null)[], at: string, window: number) {
  const end = times.indexOf(at)
  if (end < 0 || curve[end] == null) return null
  if (!window) return curve[end]
  const now = minuteOf(at)
  const baseline = times.findIndex(time => minuteOf(time) === now - window)
  if (baseline < 0 || !sameHalf(now, now - window)) return null
  const start = curve[baseline]
  return start == null || start <= -1 ? null : (1 + curve[end]) / (1 + start) - 1
}

function returns(prices: ReadonlyMap<number, number>) {
  const changes = new Map<number, number>()
  for (const [at, price] of prices) {
    const last = prices.get(at - 1)
    if (last != null && last > 0 && price > 0 && sameHalf(at - 1, at)) changes.set(at, price / last - 1)
  }
  return changes
}

function pearson(pairs: [number, number][]) {
  if (pairs.length < 15) return null
  const count = pairs.length
  const a = pairs.reduce((sum, [x]) => sum + x, 0) / count
  const b = pairs.reduce((sum, [, y]) => sum + y, 0) / count
  let covariance = 0, varianceA = 0, varianceB = 0
  for (const [x, y] of pairs) {
    covariance += (x - a) * (y - b)
    varianceA += (x - a) ** 2
    varianceB += (y - b) ** 2
  }
  return varianceA && varianceB ? covariance / Math.sqrt(varianceA * varianceB) : null
}

export function resonance(sector: ReadonlyMap<number, number>, benchmark: ReadonlyMap<number, number>) {
  const sectorMoves = returns(sector)
  const benchmarkMoves = returns(benchmark)
  const pairAt = (lag: number) => [...sectorMoves].flatMap(([at, move]) => {
    const benchmarkMove = benchmarkMoves.get(at - lag)
    return benchmarkMove != null && sameHalf(at, at - lag) ? [{ at, pair: [move, benchmarkMove] as [number, number] }] : []
  })
  const aligned = pairAt(0)
  const sample = aligned.length
  if (sample < 30) return { sample, correlation: null, direction: null, excess: null, recent: null, lag: null }

  const pairs = aligned.map(row => row.pair)
  const correlation = pearson(pairs)
  const directional = pairs.filter(([a, b]) => a !== 0 || b !== 0)
  const direction = directional.length ? directional.filter(([a, b]) => Math.sign(a) === Math.sign(b)).length / directional.length : null
  const sectorGrowth = pairs.reduce((growth, [move]) => growth * (1 + move), 1)
  const benchmarkGrowth = pairs.reduce((growth, [, move]) => growth * (1 + move), 1)
  const last = Math.max(...aligned.map(row => row.at))
  const recent = pearson(aligned.filter(row => row.at > last - 30).map(row => row.pair))
  let best: number | null = correlation
  let lag: number | null = correlation == null ? null : 0
  for (const shift of [-1, 1, -2, 2, -3, 3, -4, 4, -5, 5]) {
    const shifted = pairAt(shift)
    if (shifted.length < 30) continue
    const score = pearson(shifted.map(row => row.pair))
    if (score != null && (best == null || Math.abs(score) > Math.abs(best) + 1e-7)) {
      best = score
      lag = shift
    }
  }
  return { sample, correlation, direction, excess: sectorGrowth - benchmarkGrowth, recent, lag }
}
