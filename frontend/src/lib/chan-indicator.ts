import type { OHLC } from './chart-types'
import type { IndicatorDrawing } from './custom-chart-indicators'

interface Bound { high: number; low: number; highDate: string; lowDate: string }
interface Pivot { index: number; time: string; value: number; top: boolean }

export function chanDrawings(rows: readonly OHLC[]): IndicatorDrawing[] {
  const merged: Bound[] = []
  let rising = true
  for (const bar of rows) {
    const last = merged.at(-1)
    if (!last || (bar.high > last.high && bar.low > last.low) || (bar.high < last.high && bar.low < last.low)) {
      if (last) rising = bar.high > last.high
      merged.push({ high: bar.high, low: bar.low, highDate: bar.date, lowDate: bar.date })
      continue
    }
    if (rising ? bar.high >= last.high : bar.high <= last.high) {
      last.high = bar.high
      last.highDate = bar.date
    }
    if (rising ? bar.low >= last.low : bar.low <= last.low) {
      last.low = bar.low
      last.lowDate = bar.date
    }
  }
  const fractals: Pivot[] = [], strokes: Pivot[] = []
  for (let i = 1; i < merged.length - 1; i++) {
    const [a, b, c] = [merged[i - 1], merged[i], merged[i + 1]]
    const top = b.high > a.high && b.high > c.high && b.low > a.low && b.low > c.low
    const bottom = b.high < a.high && b.high < c.high && b.low < a.low && b.low < c.low
    if (!top && !bottom) continue
    const pivot = { index: i, time: top ? b.highDate : b.lowDate, value: top ? b.high : b.low, top }
    fractals.push(pivot)
    const last = strokes.at(-1)
    if (!last) strokes.push(pivot)
    else if (top === last.top) {
      if (top ? pivot.value > last.value : pivot.value < last.value) strokes[strokes.length - 1] = pivot
    } else if (i - last.index >= 4 && (top ? pivot.value > last.value : pivot.value < last.value)) {
      strokes.push(pivot)
    }
  }
  const centers: IndicatorDrawing[] = []
  for (let i = 3; i < strokes.length; i++) {
    const group = strokes.slice(i - 3, i + 1)
    const legs = group.slice(1).map((pivot, index) => [Math.min(group[index].value, pivot.value), Math.max(group[index].value, pivot.value)])
    const low = Math.max(...legs.map(leg => leg[0])), high = Math.min(...legs.map(leg => leg[1]))
    if (low < high) {
      centers.push({ kind: 'band', color: 'rgba(59,130,246,0.14)',
        points: [group[0], group[3]].map(pivot => ({ time: pivot.time, value: high, end_value: low })) })
      i += 2
    }
  }
  return [
    ...centers,
    { kind: 'line', color: '#3b82f6', points: strokes },
    { kind: 'circles', color: '#f59e0b', points: fractals },
  ]
}
