import { describe, expect, it } from 'vitest'
import { compareSortValues, parseTableSortValue } from './tableSortValue'

describe('tableSortValue', () => {
  it('parses percentages and signed numbers', () => {
    const a = parseTableSortValue('+12.34%')
    const b = parseTableSortValue('-5.10%')
    expect(a).toEqual({ kind: 'number', value: 12.34 })
    expect(b).toEqual({ kind: 'number', value: -5.1 })
    expect(compareSortValues(a, b, 'desc')).toBeLessThan(0)
    expect(compareSortValues(a, b, 'asc')).toBeGreaterThan(0)
  })

  it('scales Chinese and Latin money units consistently', () => {
    const yi = parseTableSortValue('1.5亿')
    const wan = parseTableSortValue('8,500万')
    const wanyi = parseTableSortValue('1.2万亿')
    expect(yi).toEqual({ kind: 'number', value: 1.5e8 })
    expect(wan).toEqual({ kind: 'number', value: 8.5e7 })
    expect(wanyi).toEqual({ kind: 'number', value: 1.2e12 })
    expect(compareSortValues(yi, wan, 'desc')).toBeLessThan(0)
    expect(compareSortValues(wanyi, yi, 'desc')).toBeLessThan(0)
  })

  it('parses dates and datetimes chronologically', () => {
    const d1 = parseTableSortValue('2026-01-15')
    const d2 = parseTableSortValue('2026-12-23')
    expect(d1.kind).toBe('number')
    expect(d2.kind).toBe('number')
    expect(compareSortValues(d2, d1, 'desc')).toBeLessThan(0)
  })

  it('treats empty markers as empty and sorts them last in both directions', () => {
    const empty = parseTableSortValue('—')
    const dash = parseTableSortValue('-')
    const num = parseTableSortValue('-10.5%')
    expect(empty.kind).toBe('empty')
    expect(dash.kind).toBe('empty')
    expect(compareSortValues(empty, num, 'asc')).toBeGreaterThan(0)
    expect(compareSortValues(empty, num, 'desc')).toBeGreaterThan(0)
  })

  it('sorts stock codes and Chinese text lexically', () => {
    const c1 = parseTableSortValue('000001.SZ')
    const c2 = parseTableSortValue('600519.SH')
    expect(c1.kind).toBe('text')
    expect(c2.kind).toBe('text')
    expect(compareSortValues(c1, c2, 'asc')).toBeLessThan(0)

    const t1 = parseTableSortValue('白酒')
    const t2 = parseTableSortValue('半导体')
    expect(compareSortValues(t1, t2, 'asc')).toBeLessThan(0)
  })

  it('extracts leading numeric token for composite cells', () => {
    expect(parseTableSortValue('19.76 -3.28%')).toEqual({ kind: 'number', value: 19.76 })
    expect(parseTableSortValue('2.50x')).toEqual({ kind: 'number', value: 2.5 })
    expect(parseTableSortValue('3 板')).toEqual({ kind: 'number', value: 3 })
  })
})
