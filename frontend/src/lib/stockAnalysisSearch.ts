export function stockAnalysisSearch(symbol: string) {
  return `?${new URLSearchParams({ symbol })}`
}

export function stockAnalysisSymbol(value: string | null): string {
  const symbol = value?.trim().toUpperCase() ?? ''
  return /^\d{6}\.(SH|SZ|BJ)$/.test(symbol) ? symbol : ''
}
