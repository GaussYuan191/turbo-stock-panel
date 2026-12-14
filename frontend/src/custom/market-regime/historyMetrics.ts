import type { MainlineRow, RegimeRow } from '@/lib/api'

// 接口按交易日升序。先计算连续天数，再裁剪可见窗口。
export function phaseWindow(rows: RegimeRow[], end?: string) {
  let streak = 0
  let lowerBound = true
  return rows.filter(row => !end || row.date <= end).map((row, i, all) => {
    const prev = all[i - 1]?.phase
    if (!row.phase || prev !== row.phase) {
      streak = 0
      lowerBound = !prev
    }
    return { row, streak: ++streak, lowerBound }
  }).slice(-20)
}

export function persistence(days: RegimeRow[], ranks: MainlineRow[], end: string) {
  const dates = days.map(d => d.date).filter(date => date <= end)
  const boards = new Map<string, Map<string, MainlineRow>>()
  for (const item of ranks) {
    if (item.date > end || item.rank > 10) continue
    const board = boards.get(item.date) ?? new Map<string, MainlineRow>()
    board.set(item.member, item)
    boards.set(item.date, board)
  }
  const history = dates.map(date => boards.get(date))
  return Array.from(boards.get(end)?.values() ?? []).map(today => {
    const windows = [3, 5, 10].map(n => {
      const known = history.slice(-n).filter(board => board != null)
      return `${known.filter(board => board?.has(today.member)).length}/${known.length}`
    })
    let streak = 0
    while (history[history.length - 1 - streak]?.has(today.member)) streak++
    return {
      today, windows, streak, lowerBound: !history[history.length - 1 - streak],
      previous: history[history.length - 2]?.get(today.member),
      priorKnown: !!history[history.length - 2],
    }
  }).sort((a, b) => a.today.rank - b.today.rank)
}
