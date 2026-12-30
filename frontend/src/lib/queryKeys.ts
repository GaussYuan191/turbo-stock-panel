/**
 * 集中管理所有 React Query key。
 *
 * - 新增查询只需在此加一行，所有消费方自动引用。
 * - SSE invalidation 基于 SSE_INVALIDATE_PREFIXES 列表，新增 key 无需改 useQuoteStream。
 */

// ===== Query Key 工厂 =====

/** 日K修正后的直接消费查询; SSE 与数据页共用, 不扩散到分钟和财务数据。 */
export const DAILY_DATA_QUERY_PREFIXES = new Set([
  'screener-cached', 'screener-prepare', 'screener-kline-batch', 'market-snapshot', 'overview-market',
  'index-quotes', 'index-daily', 'watchlist-enriched', 'kline-batch', 'kline', 'kline-period', 'kline-latest', 'stock-levels',
  'data-status', 'research-score',
  'regime-history', 'regime-latest', 'regime-states', 'regime-coverage', 'regime-phases', 'regime-mainline',
  'research-observation-trends', 'research-trend-workbench', 'limit-ladder',
  'research-market-session', 'research-industry-members', 'research-closing-session', 'research-first-yin',
  'research-sector-direction', 'research-board-context', 'research-dip-buy', 'research-portfolio-pnl-history',
])

/** 分钟落盘补拉后的体检与直接消费查询, 不影响日K/财务或独立的指数分钟数据。 */
export const MINUTE_DATA_QUERY_PREFIXES = new Set([
  'minute-gaps', 'minute-batch', 'kline-minute', 'kline-minute-range',
  'research-market-session', 'research-closing-session',
])

/** 扩展数据写入后的结构、序列和列表消费方。日K仅刷新携带扩展列的查询。 */
export const EXT_DATA_QUERY_PREFIXES = new Set([
  'research-score', 'regime-mainline', 'ext-data', 'ext-data-rows', 'ext-data-schema-all', 'ext-schema-all', 'ext-series',
  'watchlist-enriched', 'screener-cached', 'dimension-members', 'dimension-intraday',
  'table-schema', 'custom-signals-options',
  'research-market-session', 'research-industry-members',
  'research-sector-direction', 'research-board-context',
])

const screenerCachedPrefix = ['screener-cached'] as const

export const QK = {
  stockMessages: (symbol: string, kind: string, provider: string, name: string) => ['stock-messages', symbol, kind, provider, name] as const,
  engineJobsRoot: ['engine-jobs'] as const,
  engineInputs: ['engine-jobs', 'inputs'] as const,
  enginePriceViews: ['engine-jobs', 'price-views'] as const,
  engineJobs: (limit = 50) => ['engine-jobs', 'list', limit] as const,
  engineJob: (id: string) => ['engine-jobs', 'job', id] as const,
  engineJobPlan: (id: string) => ['engine-jobs', 'plan', id] as const,
  engineJobReport: (id: string, nodeId: string) => ['engine-jobs', 'report', id, nodeId] as const,
  engineJobSnapshot: (id: string, nodeId: string) => ['engine-jobs', 'snapshot', id, nodeId] as const,
  engineSchedules: (limit = 50) => ['engine-jobs', 'schedules', limit] as const,
  engineSchedule: (id: string) => ['engine-jobs', 'schedule', id] as const,
  engineScheduleCalendar: (id: string) => ['engine-jobs', 'schedule-calendar', id] as const,
  engineCalendarPresets: ['engine-jobs', 'calendar-presets'] as const,
  engineScheduleDeliveries: (id: string, limit = 50) => ['engine-jobs', 'deliveries', id, limit] as const,
  dataVersions: ['data-versions'] as const,
  extensionPackages: ['extension-packages'] as const,
  engineReleaseCandidates: ['engine-extension-packages'] as const,
  engineLicenses: ['engine-licenses'] as const,
  // 全局 / 共享 (Layout 预取)
  capabilities:   ['capabilities'] as const,
  settings:       ['settings'] as const,
  aiRouting:      ['settings', 'ai-routing'] as const,
  endpoints:      ['endpoints'] as const,
  version:        ['version'] as const,
  preferences:    ['preferences'] as const,
  desktopPets:    ['desktop-pets'] as const,
  externalSystems: ['external-systems'] as const,
  externalSystemsProxyToken: ['external-systems', 'proxy-token'] as const,
  automaticBackup: ['automatic-config-backup'] as const,
  soundPacks:     ['sound-packs'] as const,
  dataSources:    ['data-sources'] as const,
  capabilityMatrix: ['capability-matrix'] as const,
  quoteStatus:    ['quote-status'] as const,
  quoteInterval:  ['quote-interval'] as const,
  overviewMarket: (asOf?: string) => ['overview-market', asOf ?? 'latest'] as const,
  overviewPrepare: (asOf?: string) => ['overview-prepare', asOf ?? 'latest'] as const,
  overviewPublicRankings: ['overview-public-rankings'] as const,
  marketContext: (report: string, asOf?: string, symbol?: string, period?: string) =>
    ['market-context', report, asOf, symbol, period] as const,
  nationalTeam: (report: 'daily' | 'holdings', start: string, end: string) =>
    ['national-team', report, start, end] as const,
  indexQuotes:    ['index-quotes'] as const,
  indexQuotesFor: (symbols: string[]) => ['index-quotes', symbols] as const,
  indexCatalog:   ['index-catalog'] as const,

  // Watchlist
  watchlist:            ['watchlist'] as const,
  watchlistGroups:      ['watchlist-groups'] as const,
  watchlistPrepare:     (symbols: string[]) => ['watchlist-prepare', symbols] as const,
  watchlistQuotes:      (groupId: string | null = null) => ['watchlist-quotes', groupId] as const,
  personalWatch:        ['personal-watch'] as const,
  personalWatchQuotes:  ['personal-watch', 'quotes'] as const,
  quantWatchRoot:       ['quant-watch'] as const,
  quantWatchSnapshot:   (scope: string, strategies: string) => ['quant-watch', 'snapshot', scope, strategies] as const,
  observationTrends:    (symbols: string[]) => ['research-observation-trends', symbols] as const,
  trendWorkbench:       ['research-trend-workbench'] as const,
  observationLabels:    ['research-observation-labels'] as const,
  trendEventArchive:    ['research-trend-event-archive'] as const,
  portfolioLimits: ['portfolio-limits'] as const,
  portfolioQuotes:      (symbols: string[]) => ['research-portfolio-quotes', symbols] as const,
  portfolioAccounts:    ['research-portfolio-accounts'] as const,
  portfolioPnlHistory:  (days = 30) => ['research-portfolio-pnl-history', days] as const,
  researchMarketSessionRoot: ['research-market-session'] as const,
  researchMarketSession: (date?: string, samples = false) => ['research-market-session', date ?? 'latest', samples] as const,
  researchBenchmark: (symbol: string, date: string) => ['research-benchmark', symbol, date] as const,
  researchIndustryIndicesRoot: ['research-industry-indices'] as const,
  researchIndustryIndices: (date?: string) => ['research-industry-indices', date ?? 'latest'] as const,
  researchSectorDirection: (scope: string, date?: string) => ['research-sector-direction', scope, date ?? 'latest'] as const,
  researchBoardContext: (date: string) => ['research-board-context', date] as const,
  researchDipBuy: (date?: string, minBoards = 2, tolerance = 0.02) =>
    ['research-dip-buy', date ?? 'latest', minBoards, tolerance] as const,
  researchIndustryMembers: (industry: string, date: string) => ['research-industry-members', industry, date] as const,
  researchClosingSession: (date?: string) => ['research-closing-session', date ?? 'latest'] as const,
  researchFirstYin: (date?: string) => ['research-first-yin', date ?? 'latest'] as const,
  watchlistEnriched:    (ext?: string) => ['watchlist-enriched', ext ?? ''] as const,
  // 异动边缘总览 (开启监控时才查询, 参数为 min_closeness/limit)
  abnormalOverview:     (minCloseness: number, limit: number) => ['abnormal-overview', minCloseness, limit] as const,
  // 盘中异动信号聚合 (异动监控「盘中」tab)
  abnormalIntraday:     (limit: number) => ['abnormal-intraday', limit] as const,
  // 不用 watchlist- 前缀: 日K历史盘中几乎不变, 若被 SSE quotes_updated 高频失效
  // (expert 1s) 会导致全自选日K每秒重拉, staleTime 形同虚设。
  // 刷新点: staleTime 过期 + Watchlist 增删自选/改蜡烛天数时的手动失效;
  // 当日最后一根蜡烛由 Watchlist 用 enriched 实时 OHLC 前端修补 (零额外请求)。
  // symbols 不进 key: 千只自选时 key 内嵌全量拼串 (12-17KB), 增删 1 只即换 key
  // 整批重拉且新旧两份共存; 数据按 symbol upsert 进单 key, 仅天数变化换 key。
  watchlistKlineBatch:  (days: number) => ['kline-batch', days] as const,
  // 不用 watchlist- 前缀: 避免被 SSE quotes_updated 高频失效(expert 1s/pro 2s)
  // 导致每次都拉 TickFlow 触限流。分时图用固定 refetchInterval 刷新即可。
  // 同上不嵌 symbols: 单 key + 按 symbol 增量合并, 请求集合由视口收敛
  // (见 lib/minuteBatchIncremental.ts)。
  minuteBatch:          () => ['minute-batch'] as const,
  instrumentSearch:     (q: string, assetTypes?: string) => ['instrument-search', q, assetTypes ?? 'stock'] as const,

  // Screener
  screener:             ['screener'] as const,
  screenerStrategies:   (assetType: string = 'stock', timeframe: '1d' | '1m' | 'all' = '1d') => ['screener-strategies', assetType, timeframe] as const,
  /** 策略池 v2 (后端权威: 条目/分组/档案库), 排序是本地视图偏好不进 key */
  strategyPool:         ['strategy-pool'] as const,
  strategyList:         (assetType: string = 'all', timeframe = '1d', includeResearch = false) =>
                          ['strategies', assetType, timeframe, includeResearch] as const,
  screenerCachedPrefix,
  screenerPrepare: (asset: string, ids: string[], date?: string) => ['screener-prepare', asset, ids, date ?? ''] as const,
  screenerCachedSummary: [...screenerCachedPrefix, 'summary'] as const,
  screenerCachedResult: (strategyId: string, asOf?: string, ext?: string) => [...screenerCachedPrefix, 'strategy', strategyId, asOf ?? '', ext ?? ''] as const,
  screenerCached:       (asOf?: string, ext?: string) => [...screenerCachedPrefix, 'all', asOf ?? '', ext ?? ''] as const,
  screenerKlineBatch:   (symbols: string) => ['screener-kline-batch', symbols] as const,
  /** 扩展列迷你图: 列集 (含显示周期和天数) + 日期 + 标的集。 */
  extSeriesAll:        ['ext-series'] as const,
  extSeries:           (colsKey: string, date?: string | null, symbolsKey?: string) => ['ext-series', colsKey, date ?? '', symbolsKey ?? ''] as const,
  marketSnapshot:       ['market-snapshot'] as const,
  limitLadder:          (asOf?: string) => ['limit-ladder', asOf] as const,

  // Backtest
  backtestStatus:       ['backtest-status'] as const,
  backtestCandidates:   ['backtest-candidates'] as const,
  factorColumns:        ['backtest-factor-columns'] as const,
  factorLibrary:        (assetType: string) => ['factors-library', assetType] as const,
  /** 统一定义目录 (信号+因子, P4) — 定义选择器数据源 */
  definitions:          ['definitions'] as const,
  resourceCatalog:      ['resource-catalog'] as const,
  /** 用户自定义仓位策略 (设置→定义 与 回测设置共用) */
  positionPolicies:     ['backtest-position-policies'] as const,
  miningRuns:           ['backtest-mining-runs'] as const,
  miningAvailability:   (assetType: string, profile: string, start: string, end: string) =>
                          ['backtest-mining-availability', assetType, profile, start, end] as const,
  miningRun:            (id: string) => ['backtest-mining-run', id] as const,
  miningResult:         (id: string) => ['backtest-mining-result', id] as const,
  miningConfig:         ['backtest-mining-config'] as const,
  miningLock:           ['backtest-mining-lock'] as const,
  guardianOverview:     ['backtest-guardian-overview'] as const,
  guardianRuns:         ['backtest-guardian-runs'] as const,
  labReport:            ['backtest-lab-report'] as const,
  researchCandidates:  ['research-candidates'] as const,
  strategyLinkOptions: (assetType?: 'stock' | 'etf') => assetType
    ? ['strategy-link-options', assetType] as const
    : ['strategy-link-options'] as const,
  strategyDetail:       (id: string) => ['strategy-detail', id] as const,
  strategyAiMemory:     (outcome: string = 'all') => ['strategy-ai-memory', outcome] as const,

  // Data / Pipeline
  dataStatus:           ['data-status'] as const,
  dataIntegrity:        ['data-integrity'] as const,
  /** 分钟数据缺口体检 (发现本地分区中不完整的 标的×交易日) */
  minuteGaps:           ['minute-gaps'] as const,
  pipelineJobs:         ['pipeline-jobs'] as const,
  pipelineJob:          (id: string) => ['pipeline-job', id] as const,
  extData:              ['ext-data'] as const,
  extDataRows:          (id: string, date?: string, limit?: number, columns?: string) => ['ext-data-rows', id, date, limit, columns] as const,
  dimensionMembers:     (id: string, field: string, value: string, date?: string) => ['dimension-members', id, field, value, date] as const,
  dimensionIntraday:    (id: string, field: string, value: string, date?: string) => ['dimension-intraday', id, field, value, date] as const,
  analysisMenus:        ['analysis-menus'] as const,
  analysisMenu:         (id: string) => ['analysis-menu', id] as const,
  extPages:             ['ext-pages'] as const,
  extPagesSourceNamespaces: ['ext-pages', 'source-namespaces'] as const,

  // Kline
  chartIndicatorLibrary: ['chart-indicators'] as const,
  chartIndicatorValues: (symbol: string, timeframe: string, program: string, source: string) =>
    ['chart-indicator-values', symbol, timeframe, program, source] as const,
  kline:                (symbol: string, start: string, end: string, extColumns?: string) =>
                           ['kline', symbol, start, end, extColumns ?? ''] as const,
  // 批量标的名称查询键: 排序后 join — 同一集合不同来源顺序 (draft/分组成员/
  // 持仓+订单合并) 得到同一键, 复用缓存而不是各拼各的重复请求。
  instrumentNames:      (symbols: readonly string[]) =>
                         ['instrument-names', [...new Set(symbols)].sort().join(',')] as const,
  klineLatest:          (symbol: string) => ['kline-latest', symbol] as const,
  klinePeriod:          (symbol: string, period: string, end: string, start?: string) =>
                           ['kline-period', symbol, period, end, start ?? ''] as const,
  researchScore: (symbol: string, flow: string) => ['research-score', symbol, flow] as const,
  stockLevels:          (symbol: string, days?: number) => ['stock-levels', symbol, days ?? 120] as const,
  stockResearch:        (symbol: string, section: string) => ['stock-research', symbol, section] as const,
  eventCalendars:       ['event-calendar'] as const,
  eventCalendar:        (today: string, days: number) => ['event-calendar', today, days] as const,
  eventCalendarFacts:   (symbol: string, since: string, today: string) =>
                           ['event-calendar-facts', symbol, since, today] as const,
  klineMinute:          (symbol: string, date: string) =>
                             ['kline-minute', symbol, date] as const,
  klineMinuteRange:     (symbol: string, days: number) =>
                             ['kline-minute-range', symbol, days] as const,
  indexDaily:           (symbol: string, start: string, end: string) =>
                             ['index-daily', symbol, start, end] as const,
  indexMinute:          (symbol: string, date: string) =>
                             ['index-minute', symbol, date] as const,

  // Schema
  extDataSchemaAll:     ['ext-data-schema-all'] as const,
  tableSchema:          (table: string) => ['table-schema', table] as const,

  // Custom Signals
  customSignals:        ['custom-signals'] as const,
  customSignalsOptions: ['custom-signals-options'] as const,

  // Monitor (监控规则 + 触发记录)
  monitorRules:         ['monitor-rules'] as const,
  monitorRuleOptions:   ['monitor-rule-options'] as const,
  lots:                 ['lots'] as const,
  lotsClosed:           (account?: string) => ['lots-closed', account ?? ''] as const,
  lotsKline:            (symbols: string) => ['lots-kline', symbols] as const,
  preTradeRisk:         (symbol: string, paramsKey: string) => ['pre-trade-risk', symbol, paramsKey] as const,
  portfolioCash:        ['portfolio-cash'] as const,
  portfolioCorrelation: (account?: string) => ['portfolio-correlation', account ?? ''] as const,
  cockpitSnapshot:      (session?: string) => ['cockpit-snapshot', session ?? 'auto'] as const,

  // 模拟盘 (多账户: 键按账户隔离; paperAll 作账户无关失效前缀)
  paperAll:             ['paper'] as const,
  apiTokens:            ['settings', 'api-tokens'] as const,
  paperAccounts:        ['paper', 'accounts'] as const,
  paperOverview:        (acc: string) => ['paper', 'overview', acc] as const,
  paperOrders:          (acc: string) => ['paper', 'orders', acc] as const,
  paperTrades:          (acc: string) => ['paper', 'trades', acc] as const,
  paperNav:             (acc: string) => ['paper', 'nav', acc] as const,
  paperStats:           (acc: string) => ['paper', 'stats', acc] as const,
  paperRounds:          (acc: string) => ['paper', 'rounds', acc] as const,
  paperCompare:         ['paper', 'compare'] as const,
  paperAutoRules:       (acc: string) => ['paper', 'auto-rules', acc] as const,
  alerts:               (source?: string) => ['alerts', source ?? ''] as const,

  // AI 大盘复盘
  reviewReports:        ['review-reports'] as const,
  reviewContext:        (asOf?: string, slot?: string, groupId?: string | null) =>
                          ['review-context', asOf ?? 'latest', slot ?? 'auto', groupId ?? ''] as const,

  // 每日复盘总结与交易日志
  journalMeta:          ['journal-meta'] as const,
  journalSnapshot:      (date?: string) => ['journal-snapshot', date ?? 'latest'] as const,
  journalEntries:       (limit = 90) => ['journal-entries', limit] as const,
  journalStats:         (days = 30) => ['journal-stats', days] as const,

  // 概念涨幅轮动矩阵
  rpsRotation:          (days: number) => ['rps-rotation', days] as const,

  // 市场环境(Regime) — 日级离线计算, 不进 SSE 刷新
  // 历史查询键 = 实际请求三元组 (影响结果的参数全部进键): 'all' 在 coverage
  // 到达前后 start/end 不同 → 自动换键重拉, 不会把默认窗口数据当"全部"展示。
  regimeHistory:        (range: { start?: string; end?: string; limit?: number }) =>
                         ['regime-history', range.start ?? '', range.end ?? '', range.limit ?? 0] as const,
  // 失效用裸前缀: 前缀匹配所有历史查询变体 (regimeHistory() 带哨兵值匹配不到任何键)
  regimeHistoryPrefix:  ['regime-history'] as const,
  regimeLatest:         ['regime-latest'] as const,
  regimeStates:         (days: number, end?: string) => end ? ['regime-states', days, end] as const : ['regime-states', days] as const,
  regimeCoverage:       ['regime-coverage'] as const,
  regimePhases:         (start?: string, end?: string) => ['regime-phases', start ?? '', end ?? ''] as const,
  regimeMainlineMetrics: (kind: string, date: string, members: string[]) =>
    ['regime-mainline', kind, 'metrics', date, members] as const,
  regimeMainline:       (kind: string, start?: string, end?: string) => ['regime-mainline', kind, start ?? '', end ?? ''] as const,
  // 板块切换 (盘中轮动, 全量分钟聚合) — 30s 前端轮询刷新; seriesKey = 自定义展示板块清单,
  // filterKey = 自动活跃榜行数与排除名单 (会改变结果的参数必须进查询键)
  sectorRotation:       (kind: string, flow?: string, bucket?: number, seriesKey?: string, filterKey?: string) => ['sector-rotation', kind, flow ?? '', bucket ?? 5, seriesKey ?? '', filterKey ?? ''] as const,
  // 板块切换的指数叠加线 (核心四只, 默认上证) — 分钟取当日, 日K取昨收基准
  sectorRotationIndexMinute: (symbol: string, date?: string) => ['sector-rotation-index-minute', symbol, date ?? ''] as const,
  sectorRotationIndexDaily:  (symbol: string) => ['sector-rotation-index-daily', symbol] as const,
  // 扩展表 schema 清单 (板块切换的资金流列选择器等)
  extSchemaAll:         ['ext-schema-all'] as const,

  // K线策略盲盒训练
  klineTrainingStatus:   ['kline-training', 'status'] as const,
  klineTrainingSessions: ['kline-training', 'sessions'] as const,

  // AI 交易分析与策略提炼
  tradeAiStatus:         ['trade-ai-analysis', 'status'] as const,
  tradeAiProfiles:       ['trade-ai-analysis', 'profiles'] as const,
  tradeAiSessions:       ['trade-ai-analysis', 'sessions'] as const,
  tradeAiSession:        (id: string) => ['trade-ai-analysis', 'session', id] as const,
} as const

// ===== SSE 应该 invalidate 的 key 前缀列表 =====
// 新增需要 SSE 推送的查询，只需在此加一行
//
// 策略明细与策略监控结果在 useQuoteStream 共用节流，避免两种事件重复拉取明细。

export const SSE_INVALIDATE_PREFIXES = [
  // 精确前缀: 只命中自选页的实时数据 (quotes/enriched)。不能用宽泛的 'watchlist' ——
  // 会误伤 ['watchlist'] (自选列表) 和 ['watchlist-groups'] (分组配置, 只随手动操作变化)。
  // 旧设置里的 'watchlist' 单开关由 useQuoteStream 兼容读取。
  'watchlist-quotes',
  'watchlist-enriched',
  'index-quotes',
  'overview-market',
  'limit-ladder',
  // 概念/行业分析的全市场快照 (#419): 后端读最新日内缓存, 行情更新后需重取,
  // 否则停留页面时板块聚合数值一直停留旧值。仅两页打开时才实际发请求。
  'market-snapshot',
] as const
