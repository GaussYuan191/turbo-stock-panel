import { isValidElement, type ReactNode } from 'react'

export type SortDirection = 'asc' | 'desc'

export type ParsedSortValue =
  | { kind: 'empty' }
  | { kind: 'number'; value: number }
  | { kind: 'text'; value: string }

const EMPTY_MARKERS = new Set(['', '-', '--', '—', '–', 'N/A', 'n/a', 'null', 'undefined', '待补', '暂无'])

const DATE_RE = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?/
const STOCK_CODE_RE = /^\d{6}\.(?:SH|SZ|BJ)$/i
const NUMBER_RE = /^[¥$￥]?\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(万亿|亿|万|千|bps|%|x|×|K|M|B|元|股|手|只|天|板|次|个|笔|分)?$/i

const UNIT_SCALE: Record<string, number> = {
  '万亿': 1e12,
  '亿': 1e8,
  '万': 1e4,
  '千': 1e3,
  k: 1e3,
  m: 1e6,
  b: 1e9,
}

/**
 * Recursively extract readable text from a ReactNode.
 * Skips aria-hidden decorative elements (e.g. icons/arrows).
 */
export function extractReactText(node: ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) {
    return node.map(extractReactText).filter(Boolean).join(' ').replace(/\s+/g, ' ').trim()
  }
  if (isValidElement(node)) {
    const props = node.props as { 'aria-hidden'?: boolean | string; children?: ReactNode }
    if (props?.['aria-hidden'] === true || props?.['aria-hidden'] === 'true') return ''
    return extractReactText(props?.children)
  }
  return ''
}

/**
 * Parse a cell's raw text or explicit numeric sort value into a typed comparable value.
 */
export function parseTableSortValue(raw: unknown): ParsedSortValue {
  if (raw == null) return { kind: 'empty' }
  if (typeof raw === 'number') {
    return Number.isFinite(raw) ? { kind: 'number', value: raw } : { kind: 'empty' }
  }
  if (typeof raw === 'boolean') {
    return { kind: 'number', value: raw ? 1 : 0 }
  }
  const text = String(raw).trim()
  if (EMPTY_MARKERS.has(text)) return { kind: 'empty' }

  // Stock ticker (e.g. 002048.SZ) -> lexical compare
  if (STOCK_CODE_RE.test(text)) {
    return { kind: 'text', value: text.toUpperCase() }
  }

  // Date / datetime prefix
  const dateMatch = text.match(DATE_RE)
  if (dateMatch) {
    const [, y, m, d, hh = '0', mm = '0', ss = '0'] = dateMatch
    const ts = Date.UTC(Number(y), Number(m) - 1, Number(d), Number(hh), Number(mm), Number(ss))
    if (Number.isFinite(ts)) return { kind: 'number', value: ts }
  }

  // Single financial/numeric token (optionally with unit/suffix)
  const numMatch = text.match(NUMBER_RE)
  if (numMatch) {
    const [, numStr, unit = ''] = numMatch
    const base = Number(numStr.replace(/,/g, ''))
    if (Number.isFinite(base)) {
      const scale = UNIT_SCALE[unit.toLowerCase()] ?? UNIT_SCALE[unit] ?? 1
      return { kind: 'number', value: base * scale }
    }
  }

  // First token fallback for composite cells like "19.76 -3.28%" or "2.50万 +1.2%"
  const firstToken = text.split(/\s+/)[0]
  if (firstToken && firstToken !== text && !STOCK_CODE_RE.test(firstToken)) {
    const tokDate = firstToken.match(DATE_RE)
    if (tokDate) {
      const [, y, m, d] = tokDate
      const ts = Date.UTC(Number(y), Number(m) - 1, Number(d))
      if (Number.isFinite(ts)) return { kind: 'number', value: ts }
    }
    const tokNum = firstToken.match(NUMBER_RE)
    if (tokNum) {
      const [, numStr, unit = ''] = tokNum
      const base = Number(numStr.replace(/,/g, ''))
      if (Number.isFinite(base)) {
        const scale = UNIT_SCALE[unit.toLowerCase()] ?? UNIT_SCALE[unit] ?? 1
        return { kind: 'number', value: base * scale }
      }
    }
  }

  return { kind: 'text', value: text }
}

/**
 * Compare two parsed sort values. Empty values always sort last regardless of direction.
 */
export function compareSortValues(a: ParsedSortValue, b: ParsedSortValue, dir: SortDirection): number {
  if (a.kind === 'empty' && b.kind === 'empty') return 0
  if (a.kind === 'empty') return 1
  if (b.kind === 'empty') return -1

  const factor = dir === 'asc' ? 1 : -1
  if (a.kind === 'number' && b.kind === 'number') {
    if (a.value === b.value) return 0
    return (a.value - b.value) * factor
  }
  const sa = a.kind === 'number' ? String(a.value) : a.value
  const sb = b.kind === 'number' ? String(b.value) : b.value
  return sa.localeCompare(sb, 'zh-CN', { numeric: true }) * factor
}
