import { expect, it } from 'vitest'
import { buildBoardLadder } from './BoardLeaders'

it('counts consecutive limit-ups without increasing the height for failed attempts', () => {
  const result = buildBoardLadder({
    as_of: '2026-12-03',
    tiers: [
      { boards: 5, count: 1, stocks: [{ symbol: '000001.SZ', status: 'failed' }] },
      { boards: 3, count: 2, stocks: [
        { symbol: '600519.SH', status: 'limit_up' }, { symbol: '000002.SZ', status: 'broken' },
      ] },
      { boards: 1, count: 1, stocks: [{ symbol: '000004.SZ', status: 'limit_up' }] },
    ],
  })
  expect(result.heights).toEqual([[3, 1]])
  expect(result.rows).toHaveLength(3)
})
