import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity, ArrowLeftRight, ArrowUpRight, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, GripVertical, Minimize2, Minus, MousePointer2, PanelBottom, Pin, Plus, Repeat2, SlidersHorizontal, Undo2, X } from 'lucide-react'
import { Logo } from '@/components/Logo'
import { QUOTE_STREAM_PATH, ApiError, api, type WatchlistGroup, type WatchlistQuote } from '@/lib/api'
import { DEFAULT_PET_SETTINGS, DESKTOP_WATCH_EVENT, useDesktopBridge, type DesktopPetSettings, type DesktopWatchPreferences, type DesktopWatchSurface, type TickerDock } from '@/lib/desktopWatchBridge'
import { QK } from '@/lib/queryKeys'
import { createRevisionTracker, useDocumentVisible } from '@/lib/refreshPolicy'
import { useTheme } from '@/lib/theme'
import { fmtAssetPrice, fmtPct, priceColorClass } from '@/lib/format'
import { useQuoteClock } from '@/lib/useQuoteClock'
import { cnToday } from '@/lib/kline'
import { subscribeDesktopPetActivity } from '@/lib/desktopPetEvents'
import { advanceQuoteFreshness, quoteFreshnessLabel } from '@/lib/quote-freshness'
import { usePortfolioValuation } from '@/custom/research-flow/portfolioValuation'
import { WatchPet } from './WatchPet'
import { alertSignals, petSignal, quoteSignal, reviewSignal } from './pet/signalHub'
import { IDLE, PetStateMachine } from './pet/petStateMachine'
import { GARDEN_IDLE_ACTIONS, GARDEN_ROUTINE_ACTIONS, GARDEN_STOCK_ACTIONS, type PetDecision, type PetSignal } from './pet/contracts'
import { gardenIdleSignal, GARDEN_IDLE_LABELS, hasGardenIdleAction, useGardenIdleActions } from './pet/gardenIdleActions'
import { petAsset, petSkinsQuery } from './pet/petApi'
import { usePetSignals } from './pet/usePetSignals'
import { usePortfolioCloseSignal } from './pet/usePortfolioCloseSignal'
import { actionCaption, characterActionLabel, routineGroupLabel, usesMarketMemes } from './pet/memes'
import { gardenSession, gardenTrading, PET_PRIORITY } from './pet/marketSession'
import './desktop-watch.css'

const DEFAULT_PREFERENCES: DesktopWatchPreferences = {
  group_id: null, resident: false, tray: false, visible: true, through: false, expanded: false, shortcut: null,
  composited: false, opacity: { ball: 88, panel: 88, ticker: 92 },
  ticker_layout: { dock: 'free', columns: 3, max_columns: 20, auto_scroll: false },
}
const ICON_BUTTON = 'inline-grid h-7 w-7 shrink-0 place-items-center rounded-btn text-muted hover:bg-hover hover:text-foreground focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent disabled:opacity-35'
const SURFACE_LABELS = { ball: '悬浮球', panel: '展开面板', ticker: '行情横幅' } satisfies Record<DesktopWatchSurface, string>
const TICKER_QUOTE_WIDTH = 160
const LAST_GARDEN_GREETING = 'tsp-desktop-pet-garden-greeting'

function surfaceOpacity(value: number): CSSProperties {
  return { '--watch-alpha': value / 100 } as CSSProperties
}

function useTickerStream(enabled: boolean, refresh: () => void, refreshMembership: () => void,
  onSignal?: (type: 'alert' | 'review', payload: string) => void) {
  const [connected, setConnected] = useState(false)
  const latestRefresh = useRef(refresh)
  latestRefresh.current = refresh
  const latestMembership = useRef(refreshMembership)
  latestMembership.current = refreshMembership
  const latestAlert = useRef(onSignal)
  latestAlert.current = onSignal
  const listensForAlerts = Boolean(onSignal)

  useEffect(() => {
    setConnected(false)
    if (!enabled) return
    const events = new EventSource(QUOTE_STREAM_PATH)
    const revisions = createRevisionTracker()
    let timer: number | undefined
    const flush = () => {
      window.clearTimeout(timer)
      timer = undefined
      latestRefresh.current()
    }
    const membership = () => { latestMembership.current(); flush() }
    events.onopen = () => { setConnected(true); membership() }
    events.onerror = () => setConnected(false)
    events.addEventListener('watchlist_updated', flush)
    events.addEventListener('personal_watch_updated', membership)
    events.addEventListener('data_updated', flush)
    if (listensForAlerts) {
      events.addEventListener('strategy_alert', (event: MessageEvent<string>) => latestAlert.current?.('alert', event.data))
      events.addEventListener('review_progress', (event: MessageEvent<string>) => latestAlert.current?.('review', event.data))
    }
    events.addEventListener('quotes_updated', (event: MessageEvent<string>) => {
      if (revisions.accept('quote', event.data) && timer === undefined) {
        timer = window.setTimeout(flush, 1500)
      }
    })
    return () => {
      window.clearTimeout(timer)
      events.close()
    }
  }, [enabled, listensForAlerts])
  return enabled && connected
}

function QuoteTile({ quote, now, onOpen, fullWidth }: { quote: WatchlistQuote; now: number; onOpen: () => void; fullWidth: boolean }) {
  const { symbol, asset_type, name, price, change_amount, change_pct, quote_freshness } = quote
  const freshness = advanceQuoteFreshness(quote_freshness, now - quote_freshness.checked_at)
  const warning = ['delayed', 'stale', 'missing', 'unknown'].includes(freshness.state)
  const change = `${change_amount != null && change_amount > 0 ? '+' : ''}${fmtAssetPrice(change_amount, asset_type)}`
  if (fullWidth) {
    return (
      <button type="button" onClick={onOpen} aria-label={`查看 ${name || symbol}`} title={`${symbol} · 涨跌额 ${change} · ${freshness.message}`}
        className="grid h-[43px] w-full shrink-0 grid-cols-[minmax(0,1fr)_74px_70px] items-center gap-2 px-2.5 text-left hover:bg-accent/10 focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent">
        <span className="min-w-0">
          <span className="block truncate text-xs font-semibold leading-4">{name || symbol}</span>
          <span className={`block truncate text-[10px] leading-4 ${warning ? 'text-warning' : 'text-muted'}`}>
            {symbol.slice(0, 6)} · {quoteFreshnessLabel(freshness)}
          </span>
        </span>
        <span className="text-right font-mono text-[13px] font-semibold tabular-nums">{fmtAssetPrice(price, asset_type)}</span>
        <span className={`text-right font-mono text-[11px] font-semibold tabular-nums ${priceColorClass(change_pct)}`}>{fmtPct(change_pct)}</span>
      </button>
    )
  }
  return (
    <button type="button" onClick={onOpen} aria-label={`查看 ${name || symbol}`} title={`${symbol} · ${freshness.message}`}
      className="flex h-full min-w-0 flex-col justify-center rounded-btn border border-transparent px-2.5 text-left hover:border-accent/40 hover:bg-accent/10 focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent">
      <div className="flex min-w-0 items-center gap-1.5 leading-4">
        <span className="min-w-0 truncate text-[12px] font-semibold text-foreground">{name || symbol}</span>
        <span className="shrink-0 font-mono text-[10px] text-muted">{symbol.slice(0, 6)}</span>
        {asset_type !== 'stock' && <span className="ml-auto shrink-0 text-[9px] text-accent">{asset_type === 'etf' ? 'ETF' : '指数'}</span>}
      </div>
      <div className="flex items-baseline justify-between gap-2 font-mono tabular-nums leading-5">
        <span className="text-[15px] font-semibold text-foreground">{fmtAssetPrice(price, asset_type)}</span>
        <span className={`text-xs font-semibold ${priceColorClass(change_pct)}`}>{fmtPct(change_pct)}</span>
      </div>
      <div className="flex items-center justify-between gap-1 leading-4">
        <span className={`font-mono text-[10px] tabular-nums ${priceColorClass(change_amount)}`}>{change}</span>
        <span className={`truncate text-[10px] ${warning ? 'text-warning' : 'text-muted'}`}>{quoteFreshnessLabel(freshness)}</span>
      </div>
    </button>
  )
}

function FloatingBall({ quotes, now, active, connected, unauthorized, through, opacity, expand }: {
  quotes: WatchlistQuote[]; now: number; active: boolean; connected: boolean; unauthorized: boolean;
  through: boolean; opacity: number; expand: () => void;
}) {
  const [index, setIndex] = useState(0)
  const [hover, setHover] = useState(false)
  const pointer = useRef<[number, number] | null>(null)
  const quote = quotes.length ? quotes[index % quotes.length] : undefined
  useEffect(() => {
    if (!active || hover || quotes.length < 2) return
    const timer = window.setInterval(() => setIndex(current => (current + 1) % quotes.length), 4500)
    return () => window.clearInterval(timer)
  }, [active, hover, quotes.length])

  const freshness = quote && advanceQuoteFreshness(quote.quote_freshness, now - quote.quote_freshness.checked_at)
  const change = quote?.change_pct ?? 0
  const trend = change > 0 ? 'up' : change < 0 ? 'down' : 'flat'
  return (
    <main aria-label="盯盘悬浮球" data-trend={trend} style={surfaceOpacity(opacity)}
      className="desktop-watch-shell desktop-watch-ball flex h-full w-full overflow-hidden text-foreground">
      <button type="button" className="pywebview-drag-region flex h-full w-full flex-col items-center justify-center rounded-full text-center hover:bg-accent/10 focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-accent"
        aria-label="展开盯盘悬浮球" title={through ? '鼠标穿透已启用，可从托盘恢复' : `${quote?.name ?? quote?.symbol ?? '盯盘'}${freshness ? ` · ${quoteFreshnessLabel(freshness)}` : ''} · 单击展开，拖动可移动`}
        onPointerEnter={() => setHover(true)} onPointerLeave={() => setHover(false)}
        onPointerDown={event => { pointer.current = [event.screenX, event.screenY] }}
        onClick={event => {
          const start = pointer.current
          pointer.current = null
          if (event.detail && start && Math.hypot(event.screenX - start[0], event.screenY - start[1]) > 7) return
          expand()
        }}>
        {quote ? <span className="max-w-[49px] truncate text-[9px] leading-3 text-foreground">{quote.name || quote.symbol.slice(0, 6)}</span>
          : <Logo size={17} className="text-accent" />}
        <span className={`max-w-[57px] truncate font-mono text-[13px] font-semibold tabular-nums leading-[16px] ${change ? priceColorClass(change) : ''}`}>
          {quote ? fmtAssetPrice(quote.price, quote.asset_type) : unauthorized ? '待登录' : '盯盘'}
        </span>
        {quote ? <span className={`font-mono text-[9px] font-semibold tabular-nums leading-3 ${priceColorClass(quote.change_pct)}`}>{fmtPct(quote.change_pct)}</span>
          : <span className="text-[8px] text-muted">{connected ? '暂无自选' : '单击展开'}</span>}
      </button>
    </main>
  )
}

export function DesktopWatch() {
  useTheme()
  const qc = useQueryClient()
  const bridge = useDesktopBridge()
  const params = new URLSearchParams(window.location.search)
  const nativeWindow = params.get('native') === '1'
  const isPet = nativeWindow && params.get('mode') === 'pet'
  const isCompact = isPet || (nativeWindow && params.get('mode') === 'ball')
  const [prefs, setPrefs] = useState<DesktopWatchPreferences | null>(nativeWindow ? null : DEFAULT_PREFERENCES)
  const [petRevision, setPetRevision] = useState(0)
  const lastGreeting = useRef<string>()
  const [petConfigOpen, setPetConfigOpen] = useState(false)
  const [pill, setPill] = useState(0)
  const machine = useRef(new PetStateMachine())
  const previousMood = useRef<PetDecision['slot']>('idle')
  const visible = useDocumentVisible() && prefs?.visible !== false
  const personal = useQuery({
    queryKey: QK.personalWatchQuotes, queryFn: () => api.personalWatch(true),
    enabled: visible && prefs !== null, retry: false, staleTime: 1500,
    refetchInterval: visible && prefs !== null ? 15_000 : false,
  })
  const personalMode = personal.data?.enabled === true
  const legacyBackend = personal.error instanceof ApiError && personal.error.status === 404 && !personal.data
  const scopeKnown = personal.data !== undefined || legacyBackend
  const personalSymbols = useMemo(() => new Set(personal.data?.targets.map(target => target.symbol)), [personal.data?.targets])
  const personalMembership = JSON.stringify([...personalSymbols].sort())
  const savedPetSettings = prefs?.pet ?? DEFAULT_PET_SETTINGS
  const petSettings = useMemo(() => personalMode ? {
    ...savedPetSettings,
    scope: savedPetSettings.scope === 'paper' ? 'group' as const : savedPetSettings.scope,
    focus_symbol: personalSymbols.has(savedPetSettings.focus_symbol) ? savedPetSettings.focus_symbol : '',
    market_alerts: false,
  } : savedPetSettings, [savedPetSettings, personalMode, personalSymbols])
  const skinList = useQuery({ ...petSkinsQuery, enabled: isPet })
  const selectedSkin = skinList.data?.items.find(item => item.id === petSettings.pet_id)
    ?? skinList.data?.items.find(item => item.id === DEFAULT_PET_SETTINGS.pet_id)
  const paperAccounts = useQuery({ queryKey: QK.paperAccounts, queryFn: api.paperAccounts,
    enabled: isPet && petConfigOpen && petSettings.scope === 'paper', staleTime: 60_000, retry: false })
  const pushPet = useCallback((signal: PetSignal) => {
    if (!machine.current.push(signal, Date.now())) return false
    setPetRevision(revision => revision + 1)
    return true
  }, [])
  const [actionError, setActionError] = useState('')
  const [changingGroup, setChangingGroup] = useState(false)
  const [appearance, setAppearance] = useState(false)
  const [layoutOpen, setLayoutOpen] = useState(false)
  const [toolbarOpen, setToolbarOpen] = useState(false)
  const tickerResize = useRef(Promise.resolve())
  const [listWidth, setListWidth] = useState(0)
  const [firstQuote, setFirstQuote] = useState(0)
  const [draftOpacity, setDraftOpacity] = useState<Partial<Record<DesktopWatchSurface, number>>>({})
  const opacityTimers = useRef(new Map<DesktopWatchSurface, { value: number; timer: number }>())
  const groupsRef = useRef<WatchlistGroup[]>([])
  const listRef = useRef<HTMLDivElement>(null)
  const direction = useRef<1 | -1>(1)
  const recoveryRef = useRef<HTMLButtonElement>(null)
  const prefsRequest = useRef(0)
  const group = prefs?.group_id ?? null
  const now = useQuoteClock()
  const sessionDate = isPet ? cnToday(new Date(now)) : ''

  const loadPrefs = useCallback(async () => {
    if (!bridge?.watch_state) return
    const request = ++prefsRequest.current
    try {
      const saved = await bridge.watch_state()
      if (request !== prefsRequest.current) return
      if (saved) { setPrefs({ ...DEFAULT_PREFERENCES, ...saved }); return }
    } catch { /* The window can close while the native request is in flight. */ }
    if (request === prefsRequest.current) setActionError('桌面窗口暂不可用')
  }, [bridge])
  useEffect(() => {
    void loadPrefs()
    const changed = () => void loadPrefs()
    window.addEventListener(DESKTOP_WATCH_EVENT, changed)
    return () => {
      prefsRequest.current++
      window.removeEventListener(DESKTOP_WATCH_EVENT, changed)
    }
  }, [loadPrefs, sessionDate])

  const snapshot = useQuery({
    queryKey: QK.watchlistQuotes(group), queryFn: () => api.watchlistQuotes(group),
    enabled: visible && prefs !== null && scopeKnown && !personalMode, retry: false, staleTime: 1500,
    refetchInterval: visible && prefs !== null && scopeKnown && !personalMode ? (query) => query.state.error ? 5000 : isPet ? 60_000 : 15_000 : false,
  })
  const quoteError = personal.error ?? snapshot.error
  const unauthorized = quoteError instanceof ApiError && [401, 403].includes(quoteError.status)
  const visibleSnapshot = personalMode ? personal : snapshot
  const canSignal = scopeKnown && !unauthorized && (!personal.isError || legacyBackend)
  const gardenSkin = isPet && usesMarketMemes(selectedSkin)
  const gardenBoardBreaks = useRef(new Map<string, number>())
  const phase = gardenSession(now, prefs?.trading_day)
  const gardenHoldings = usePortfolioValuation(gardenSkin && visible && !unauthorized && gardenTrading(phase) &&
    petSettings.scope !== 'paper', 'intraday')
  const lots = gardenHoldings.lots.isSuccess ? gardenHoldings.lots.data?.lots : undefined
  const registered = useMemo(() => lots && new Set(lots.map(lot => lot.symbol)), [lots])
  const held = useMemo(() => new Set(personalMode
    ? personal.data?.targets.filter(target => target.qty > 0).map(target => target.symbol)
    : lots?.filter(lot => lot.qty > 0).map(lot => lot.symbol)), [lots, personalMode, personal.data?.targets])
  const holdings = gardenHoldings.quotes.isSuccess ? gardenHoldings.rows.filter(row => !personalMode || held.has(row.holding.symbol)) : undefined
  const indexDivergence = !prefs?.expanded && !prefs?.through && !petSettings.pet_dnd &&
    hasGardenIdleAction(selectedSkin, 'garden_index_gap')
  const garden = useMemo(() => gardenSkin
    ? { phase, registered, tradingDay: prefs?.trading_day, holdings: holdings ?? [], indexDivergence, skin: selectedSkin } as const : undefined,
    [gardenSkin, phase, registered, prefs?.trading_day, holdings, indexDivergence, selectedSkin])
  const connected = useTickerStream(visible && prefs !== null && !unauthorized, () => {
    if (personalMode) void personal.refetch({ cancelRefetch: false })
    else if (scopeKnown) void snapshot.refetch({ cancelRefetch: false })
  }, () => {
    void personal.refetch({ cancelRefetch: false })
    void qc.invalidateQueries({ queryKey: QK.lots })
    void qc.invalidateQueries({ queryKey: ['research-portfolio-quotes'] })
  }, isPet ? (type, payload) => {
    if (!canSignal) return
    if (type === 'review') {
      if (personalMode) return
      const next = reviewSignal(payload, Date.now())
      if (next) pushPet(next)
      return
    }
    const stamp = Date.now()
    const watched = new Set(petSettings.scope === 'symbol' ? [petSettings.focus_symbol]
      : visibleSnapshot.data?.quotes?.map(quote => quote.symbol))
    const symbols = petSettings.market_alerts ? null : new Set([...watched, ...(garden && petSettings.scope === 'group' ? held : [])])
    const alerts = alertSignals(payload, symbols, stamp, garden && {
      phase: gardenSession(stamp, garden.tradingDay), registered, held, watched,
      reactions: selectedSkin?.id === 'tsp-garden-panda'
        ? { skin: selectedSkin, quotes: visibleSnapshot.data?.quotes ?? [], brokenAt: gardenBoardBreaks.current } : undefined,
    }, personalMode, personalSymbols)
    const otherAlert = alerts.find(signal => !signal.monitor)
    const monitors = alerts.filter(signal => signal.monitor)
    if (otherAlert && (!monitors.length || otherAlert.priority >= monitors[0].priority)) pushPet(otherAlert)
    if (monitors.length && machine.current.enqueueMonitors(monitors, stamp)) setPetRevision(revision => revision + 1)
  } : undefined)

  useEffect(() => {
    machine.current = new PetStateMachine(gardenSkin)
    gardenBoardBreaks.current.clear()
    previousMood.current = 'idle'
    setPetRevision(revision => revision + 1)
  }, [group, visible, unauthorized, petSettings.scope, petSettings.focus_symbol, gardenSkin,
    personalMode, personalMembership, canSignal, selectedSkin?.id])

  useEffect(() => {
    const expiresAt = machine.current.expiresAt
    if (!isPet || !visible || !expiresAt) return
    const timer = window.setTimeout(() => {
      machine.current.advance(Date.now())
      setPetRevision(revision => revision + 1)
    }, Math.max(0, expiresAt - Date.now()) + 5)
    return () => window.clearTimeout(timer)
  }, [isPet, visible, petRevision])
  useEffect(() => {
    if (!isPet || !visible || unauthorized) return
    return subscribeDesktopPetActivity(kind => {
      const training = kind === 'training.round_done'
      pushPet(petSignal('training', kind, Date.now(), 45, training ? 'cheer' : 'study',
        training ? 'gold' : 'calm', training ? 'none' : 'book',
        training ? '训练完成' : '研究记录已保存',
        training ? '已保存本轮 K 线训练' : '点击查看研究台账',
        { kind: 'page', path: training ? '/kline-training' : '/stock-analysis' }))
    })
  }, [isPet, visible, unauthorized, pushPet])

  const run = useCallback(async (action: () => Promise<boolean>) => {
    setActionError('')
    try {
      if (await action()) return true
    } catch { /* Desktop IPC can fail if the window is closing. */ }
    setActionError('操作失败，请重试')
    return false
  }, [])

  useEffect(() => {
    if (personalMode || group === null || snapshot.data?.group_id !== null) return
    // The workbench deleted the selected group. Keep the ticker usable and
    // persist the fallback so reopening the window starts with the same list.
    setPrefs(previous => previous && { ...previous, group_id: null })
    if (bridge?.watch_set_group) void run(() => bridge.watch_set_group!(null, group))
  }, [bridge, group, run, snapshot.data, personalMode])

  async function selectGroup(value: string) {
    const next = value || null
    setChangingGroup(true)
    try {
      if (bridge?.watch_set_group && !await run(() => bridge.watch_set_group!(next))) return
      setPrefs(previous => previous && { ...previous, group_id: next })
    } finally {
      setChangingGroup(false)
    }
  }

  if (snapshot.data) groupsRef.current = snapshot.data.groups
  const groups = groupsRef.current
  const groupListed = group === 'ungrouped' || groups.some(item => item.id === group)
  const quotes = unauthorized || !scopeKnown ? [] : visibleSnapshot.data?.quotes ?? []
  usePetSignals(isPet && visible && Boolean(prefs?.pet) && canSignal, now, petSettings, quotes, pushPet, garden, personalMode)
  const panelRows = Math.min(quotes.length, 6)
  const expanded = Boolean(prefs?.expanded)
  usePortfolioCloseSignal(isPet && visible && !expanded && !prefs?.through && canSignal && Boolean(selectedSkin?.actions.noodles),
    prefs?.trading_day, now, petSettings, pushPet, personalMode ? held : undefined)
  const petQuoteState = isPet && canSignal ? quoteSignal(quotes, petSettings, now, previousMood.current, connected, prefs?.trading_day, garden) : { baseline: IDLE }
  useGardenIdleActions(gardenSkin && visible && Boolean(prefs?.pet) && !expanded && !prefs?.through &&
    !unauthorized && !petSettings.pet_dnd, phase, petQuoteState.baseline.slot, selectedSkin, pushPet)
  const petDecision = machine.current.current(Date.now(), petQuoteState.baseline, petSettings.pet_dnd)
  const petExtreme = petQuoteState.event
  useEffect(() => {
    previousMood.current = petQuoteState.baseline.slot
  }, [petQuoteState.baseline.slot])
  useEffect(() => {
    if (!isPet || !visible || !petExtreme) return
    const greeting = petExtreme.id.startsWith('garden.greeting:')
    if (greeting && lastGreeting.current === undefined) {
      try { lastGreeting.current = localStorage.getItem(LAST_GARDEN_GREETING) ?? '' }
      catch { lastGreeting.current = '' }
    }
    if (greeting && lastGreeting.current === petExtreme.id) return
    if (pushPet({ ...petExtreme, ts: Date.now() }) && greeting) {
      lastGreeting.current = petExtreme.id
      try { localStorage.setItem(LAST_GARDEN_GREETING, petExtreme.id) }
      catch { /* Deduplication remains active in the current window. */ }
    }
  }, [isPet, visible, petExtreme, pushPet])
  useEffect(() => {
    if (!isPet || !visible || !petSettings.show_quote_pill || quotes.length < 2) return
    const timer = window.setInterval(() => setPill(index => (index + 1) % quotes.length), 15_000)
    return () => window.clearInterval(timer)
  }, [isPet, visible, petSettings.show_quote_pill, quotes.length])
  const displayedQuote = petSettings.show_quote_pill ? quotes[pill % quotes.length] : undefined
  const noticeHeight = petDecision.bubble ? (petDecision.bubble.detail ? 64 : 44) + (petDecision.bubble.speech ? 17 : 0) : 0
  const monitorNotice = Boolean(petDecision.bubble && (petDecision.monitorMetric || petDecision.bubble.speech))
  const captionHeight = !petDecision.monitorMetric && petDecision.sequence?.some(slot => selectedSkin?.actions[slot] && actionCaption(selectedSkin, slot)) ? 26 : 0
  useEffect(() => {
    if (!isPet || expanded || !prefs || !bridge?.watch_fit_pet) return
    const scale = petSettings.pet_scale
    void bridge.watch_fit_pet(Math.max(Math.round(160 * scale), monitorNotice ? 196 : 0),
      Math.round(150 * scale) + (displayedQuote ? 19 : 0) + noticeHeight + captionHeight).catch(() => {})
  }, [isPet, expanded, Boolean(prefs), bridge, petSettings.pet_scale, Boolean(displayedQuote), noticeHeight, captionHeight, monitorNotice])
  const tickerLayout = prefs?.ticker_layout ?? DEFAULT_PREFERENCES.ticker_layout
  const toolbarVisible = !isCompact && toolbarOpen
  const columns = Math.min(tickerLayout.columns, tickerLayout.max_columns)
  const pageSize = listWidth > 0 ? Math.max(1, Math.floor((listWidth + 1) / TICKER_QUOTE_WIDTH)) : columns
  const lastPage = Math.max(0, Math.ceil(quotes.length / pageSize) - 1)
  const page = Math.min(lastPage, Math.floor(firstQuote / pageSize))
  const overflow = lastPage > 0
  const tickerListVisible = !isCompact && !appearance && !layoutOpen && quotes.length > 0
  useEffect(() => {
    if (isCompact && expanded) void bridge?.watch_fit_panel?.(panelRows, appearance, petConfigOpen).catch(() => {})
  }, [bridge, isCompact, expanded, panelRows, appearance, petConfigOpen])

  useEffect(() => {
    const fit = bridge?.watch_fit_ticker
    if (isCompact || !fit) return
    let obsolete = false
    tickerResize.current = tickerResize.current.then(async () => {
      if (!obsolete) await fit(toolbarVisible)
    }).catch(() => {})
    return () => { obsolete = true }
  }, [bridge, isCompact, toolbarVisible])

  useEffect(() => {
    const setAnchor = bridge?.watch_recovery_anchor
    if (!setAnchor) return
    const button = recoveryRef.current
    if (!button) { void setAnchor(0, 0, 0, 0).catch(() => {}); return }
    const report = () => {
      const { x, y, width, height } = button.getBoundingClientRect()
      void setAnchor(Math.round(x), Math.round(y), Math.round(width), Math.round(height)).catch(() => {})
    }
    const observer = new ResizeObserver(report)
    if (button.parentElement) observer.observe(button.parentElement)
    observer.observe(button)
    report()
    return () => observer.disconnect()
  }, [bridge, isCompact, expanded, prefs?.composited])

  useLayoutEffect(() => {
    setFirstQuote(0)
  }, [group])

  useLayoutEffect(() => {
    const list = tickerListVisible ? listRef.current : null
    if (!list) return
    const measure = () => setListWidth(list.clientWidth)
    const observer = new ResizeObserver(measure)
    observer.observe(list)
    measure()
    return () => observer.disconnect()
  }, [tickerListVisible])

  const turnPage = useCallback((step: 1 | -1, loop = false) => {
    direction.current = step
    setFirstQuote(current => {
      const next = Math.min(lastPage, Math.floor(current / pageSize)) + step
      return (loop && next > lastPage ? 0 : Math.max(0, Math.min(lastPage, next))) * pageSize
    })
  }, [lastPage, pageSize])

  useEffect(() => {
    if (!tickerListVisible || !visible || !overflow || !tickerLayout.auto_scroll) return
    const list = listRef.current
    if (!list) return
    const timer = window.setInterval(() => {
      if (list.matches(':hover, :focus-within')) return
      turnPage(1, true)
    }, 3000)
    return () => window.clearInterval(timer)
  }, [tickerListVisible, visible, overflow, tickerLayout.auto_scroll, turnPage])

  async function configureTicker(dock: TickerDock | null, step: -1 | 1 | null, scroll: boolean | null) {
    if (bridge?.watch_configure_ticker && await run(() => bridge.watch_configure_ticker!(dock, step, scroll))) {
      await loadPrefs()
    }
  }

  function opacityFor(kind: DesktopWatchSurface) {
    return draftOpacity[kind] ?? prefs?.opacity[kind] ?? DEFAULT_PREFERENCES.opacity[kind]
  }

  async function commitOpacity(kind: DesktopWatchSurface) {
    const pending = opacityTimers.current.get(kind)
    if (!pending || !bridge?.watch_set_opacity) return
    window.clearTimeout(pending.timer)
    opacityTimers.current.delete(kind)
    if (await run(() => bridge.watch_set_opacity!(kind, pending.value))) {
      setPrefs(previous => previous && { ...previous, opacity: { ...previous.opacity, [kind]: pending.value } })
    }
    setDraftOpacity(previous => previous[kind] === pending.value ? { ...previous, [kind]: undefined } : previous)
  }

  function previewOpacity(kind: DesktopWatchSurface, value: number) {
    window.clearTimeout(opacityTimers.current.get(kind)?.timer)
    setDraftOpacity(previous => ({ ...previous, [kind]: value }))
    opacityTimers.current.set(kind, { value, timer: window.setTimeout(() => void commitOpacity(kind), 180) })
  }

  const status = unauthorized ? '登录已失效' : visibleSnapshot.isError ? '连接中断' : connected ? '已连接' : '正在连接'
  const openMain = (login = false, watchlist = false) => bridge?.watch_open_main
    ? void run(() => bridge.watch_open_main!(login, watchlist)) : window.location.assign(login ? '/login' : '/watchlist')
  const openQuote = (symbol: string) => bridge?.watch_open_stock
    ? void run(() => bridge.watch_open_stock!(symbol)) : openMain()

  async function expand(enabled: boolean) {
    if (!bridge?.watch_set_expanded || !await run(() => bridge.watch_set_expanded!(enabled))) return false
    setPrefs(previous => previous && { ...previous, expanded: enabled })
    if (!enabled) { setAppearance(false); setPetConfigOpen(false) }
    return true
  }

  async function playGardenAction(slot: string) {
    if (!hasGardenIdleAction(selectedSkin, slot) || !await expand(false)) return
    pushPet(gardenIdleSignal(slot, Date.now(), true))
  }

  function toggleToolbar() {
    setToolbarOpen(!toolbarOpen)
    if (toolbarOpen) {
      setAppearance(false)
      setLayoutOpen(false)
    }
  }

  async function savePet(settings: Partial<DesktopPetSettings>) {
    if (!bridge?.watch_set_pet || !await run(() => bridge.watch_set_pet!(settings))) return
    setPrefs(previous => previous && { ...previous, pet: { ...petSettings, ...settings } })
  }

  if (isPet && !expanded) {
    return <WatchPet decision={petDecision} edge={prefs?.pet_edge} quote={displayedQuote} scale={petSettings.pet_scale}
      manifest={selectedSkin} asset={selectedSkin ? filename => petAsset(selectedSkin.id, filename) : undefined}
      active={visible} through={prefs?.through} composited={prefs?.composited ?? true}
      onPoke={() => {
        const stamp = Date.now()
        const phrases = ['今天的涨跌，给不了今天的你打分。', '看盘辛苦啦，给你拍个肩。', '陪你歇一会儿，眼睛也放个假。']
        const poke = petSignal('ui', 'ui.poke', stamp, garden ? PET_PRIORITY.manual : 25, 'poke', 'gold', 'none',
          '摸摸头', phrases[Math.floor(Math.random() * phrases.length)], undefined, garden ? 0 : 3500, 'comfort')
        if (poke.decision.bubble) poke.decision.bubble.ttlMs = 2500
        pushPet(poke)
      }}
      onExpand={() => void expand(true)} onNotice={target => {
        machine.current.dismiss()
        machine.current.advance(Date.now())
        setPetRevision(revision => revision + 1)
        if (target?.kind === 'stock') openQuote(target.symbol)
        else if (target?.kind === 'page') {
          if (bridge?.watch_open_route) void run(() => bridge.watch_open_route!(target.path, target.query))
        } else void expand(true)
      }} />
  }

  if (isCompact && !expanded) {
    return <FloatingBall key={group ?? ''} quotes={quotes} now={now} active={visible} connected={connected}
      unauthorized={unauthorized} through={Boolean(prefs?.through)} opacity={prefs?.composited ? opacityFor('ball') : 100}
      expand={() => void expand(true)} />
  }

  return (
    <main aria-label={isPet ? '桌宠自选行情' : isCompact ? '悬浮球行情' : '桌面盯盘'} style={surfaceOpacity(prefs?.composited ? opacityFor(isCompact ? 'panel' : 'ticker') : 100)}
      data-toolbar-visible={toolbarVisible}
      className={`desktop-watch-shell flex h-full flex-col overflow-hidden text-foreground ${isCompact ? '' : 'desktop-watch-ticker'}`}>
      {!isCompact && !prefs?.through && <button type="button" aria-expanded={toolbarVisible} aria-controls="desktop-watch-toolbar"
        aria-label={toolbarVisible ? '收起顶部菜单' : '展开顶部菜单'} title={toolbarVisible ? '收起顶部菜单' : '展开顶部菜单'}
        className={`desktop-watch-menu-toggle ${ICON_BUTTON}`} onClick={toggleToolbar}>
        {toolbarVisible ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
      </button>}
      <header id={isCompact ? undefined : 'desktop-watch-toolbar'}
        className={`desktop-watch-header flex h-10 shrink-0 items-center gap-0.5 px-2 ${isCompact ? 'desktop-watch-panel-header' : ''}`}>
        <div className={`${isCompact || tickerLayout.dock === 'free' ? 'pywebview-drag-region' : ''} flex h-full min-w-0 flex-1 items-center gap-1.5 whitespace-nowrap`} title={prefs?.shortcut ? `${prefs.shortcut} 隐藏或恢复` : undefined}>
          <GripVertical className="pointer-events-none h-3.5 w-3.5 shrink-0 text-muted" aria-hidden="true" />
          <Logo size={17} className="pointer-events-none shrink-0 text-accent" />
          {!isPet && <h1 className="pointer-events-none truncate text-xs font-semibold">{isCompact ? '盯盘' : '桌面盯盘'}</h1>}
          <span role="status" className="pointer-events-none hidden items-center gap-1 text-[10px] text-muted min-[560px]:inline-flex">
            <span className={`h-1.5 w-1.5 rounded-full ${connected ? 'bg-accent' : 'bg-warning'}`} />{status}
          </span>
        </div>
        {personalMode ? <span className="shrink-0 px-1 text-xs text-accent">个人盯盘</span> : <select aria-label="自选分组" value={group ?? ''} onChange={event => void selectGroup(event.target.value)}
          disabled={unauthorized || prefs === null || changingGroup} className={`${isCompact ? 'max-w-[84px]' : 'max-w-[130px]'} h-7 rounded-btn border border-border/60 bg-surface/35 px-1.5 text-xs text-foreground [&>option]:bg-surface`}>
          <option value="">全部自选</option>
          <option value="ungrouped">未分组</option>
          {group && !groupListed && <option value={group}>当前分组</option>}
          {groups.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>}
        {bridge?.watch_set_opacity && prefs?.composited && <button type="button" title="调整背景透明度" aria-label="背景透明度"
          aria-expanded={appearance} className={`${ICON_BUTTON} ${appearance ? '!text-accent' : ''}`}
          onClick={() => { setLayoutOpen(false); setAppearance(current => !current) }}><SlidersHorizontal size={14} aria-hidden="true" /></button>}
        {bridge?.watch_set_resident && <button type="button" title={prefs?.resident ? '关闭主窗口后继续盯盘：开启' : '关闭主窗口后继续盯盘：关闭'}
          aria-label="关闭主窗口后继续盯盘" aria-pressed={Boolean(prefs?.resident)} disabled={!prefs?.tray}
          className={`${ICON_BUTTON} ${prefs?.resident ? '!text-accent' : ''}`}
          onClick={async () => {
            const next = !prefs?.resident
            if (await run(() => bridge.watch_set_resident!(next))) setPrefs(previous => previous && { ...previous, resident: next })
          }}><Pin size={14} aria-hidden="true" /></button>}
        {bridge?.watch_set_through && <button type="button" title="鼠标穿透，使用旁边的按钮取消" aria-label="鼠标穿透" aria-pressed={Boolean(prefs?.through)} disabled={!prefs?.tray}
          className={`${ICON_BUTTON} ${prefs?.through ? '!text-accent' : ''}`}
          onClick={async () => {
            const next = !prefs?.through
            if (await run(() => bridge.watch_set_through!(next))) setPrefs(previous => previous && { ...previous, through: next })
          }}><MousePointer2 size={14} aria-hidden="true" /></button>}
        {bridge?.watch_set_through && <button ref={recoveryRef} type="button" title="取消鼠标穿透" aria-label="取消鼠标穿透" disabled={!prefs?.through}
          className={`${ICON_BUTTON} ${isCompact ? '' : '!w-16 whitespace-nowrap text-[11px]'}`}
          onClick={() => void run(() => bridge.watch_set_through!(false))}>
          {isCompact ? <Undo2 size={14} aria-hidden="true" /> : '取消穿透'}
        </button>}
        {!isCompact && bridge?.watch_configure_ticker && <>
          <button type="button" title="横幅位置和宽度" aria-label="横幅布局" aria-expanded={layoutOpen}
            className={`${ICON_BUTTON} ${layoutOpen ? '!text-accent' : ''}`}
            onClick={() => { setAppearance(false); setLayoutOpen(current => !current) }}><PanelBottom size={14} aria-hidden="true" /></button>
          <button type="button" title="自动滚动超出的行情" aria-label="自动滚动" aria-pressed={tickerLayout.auto_scroll}
            disabled={!overflow && !tickerLayout.auto_scroll} className={`${ICON_BUTTON} ${tickerLayout.auto_scroll ? '!text-accent' : ''}`}
            onClick={() => void configureTicker(null, null, true)}><Repeat2 size={14} aria-hidden="true" /></button>
        </>}
        <button type="button" title="打开 TSP 主窗口" aria-label="打开 TSP 主窗口" className={ICON_BUTTON}
          onClick={() => openMain(unauthorized)}><ArrowUpRight size={15} aria-hidden="true" /></button>
        {isCompact && <button type="button" title={isPet ? '收起桌宠面板' : '收起悬浮球'} aria-label={isPet ? '收起桌宠面板' : '收起悬浮球'} className={ICON_BUTTON} onClick={() => void expand(false)}>
          <Minimize2 size={14} aria-hidden="true" /></button>}
        {bridge?.watch_close && <button type="button" title={prefs?.tray ? '关闭窗口，可从托盘重新打开' : '关闭窗口，可从自选页重新打开'} aria-label={isPet ? '关闭桌宠' : isCompact ? '关闭悬浮球' : '隐藏横幅'} className={ICON_BUTTON}
          onClick={() => void run(() => bridge.watch_close!())}><X size={15} aria-hidden="true" /></button>}
      </header>
      {isCompact && bridge?.watch_set_pet && <div className="shrink-0 border-b border-border/40 px-2">
        <div className="flex min-h-7 items-center justify-between gap-2">
          {isPet && <button type="button" aria-expanded={petConfigOpen} onClick={() => { setAppearance(false); setPetConfigOpen(value => !value) }}
            className="text-xs text-muted hover:text-foreground">盯盘联动配置</button>}
          <button type="button" onClick={() => void savePet({ ball_style: isPet ? 'ball' : 'pet' })}
            className="ml-auto inline-flex h-6 shrink-0 items-center gap-1 rounded-btn px-1.5 text-xs text-muted hover:bg-hover hover:text-foreground focus-visible:outline focus-visible:outline-1 focus-visible:outline-accent">
            <ArrowLeftRight size={13} aria-hidden="true" />
            {isPet ? '切换悬浮球' : '切换桌宠'}
          </button>
        </div>
        {isPet && petConfigOpen && <div className="grid grid-cols-2 gap-2 py-2 text-xs [&_input]:max-w-20">
          <label>口径 <select className="bg-surface" value={petSettings.scope} onChange={e => void savePet({ scope: e.target.value as DesktopPetSettings['scope'] })}>
            <option value="group">{personalMode ? '个人盯盘名单' : '自选组均值'}</option><option value="symbol">重点个股</option>
            {!personalMode && <option value="paper">模拟盘账户</option>}
          </select></label>
          {petSettings.scope === 'symbol' && <label>标的 <select className="max-w-[115px] bg-surface" value={petSettings.focus_symbol}
            onChange={e => void savePet({ focus_symbol: e.target.value })}>
            <option value="">请选择</option>{quotes.map(q => <option key={q.symbol} value={q.symbol}>{q.name || q.symbol}</option>)}
          </select></label>}
          {petSettings.scope === 'paper' && <label>账户 <select className="max-w-[115px] bg-surface" value={petSettings.paper_account}
            onChange={e => void savePet({ paper_account: e.target.value })}>
            <option value="">默认账户</option>
            {paperAccounts.data?.accounts.map(account => <option key={account.id} value={account.id}>{account.name}</option>)}
          </select></label>}
          <label>角色大小 <select className="bg-surface" value={petSettings.pet_scale} onChange={e => void savePet({ pet_scale: Number(e.target.value) })}>
            <option value={0.75}>小</option><option value={1}>中</option><option value={1.25}>大</option><option value={1.5}>特大</option>
          </select></label>
          <label>皮肤 <select className="max-w-[110px] bg-surface" value={selectedSkin?.id ?? ''} disabled={!skinList.data?.items.length}
            onChange={e => void savePet({ pet_id: e.target.value })}>
            {!selectedSkin && <option value="">{skinList.isPending ? '加载中…' : '请选择皮肤'}</option>}
            {skinList.data?.items.map(skin => <option key={skin.id} value={skin.id}>{skin.name}</option>)}
          </select></label>
          {(['surge', 'plunge'] as const).map(key => <label key={key}>{key === 'surge' ? '上涨' : '下跌'} %
            <input type="number" min={0.5} max={30} step={0.5} className="ml-1 w-12 rounded border border-border bg-surface"
              key={petSettings[key]} defaultValue={petSettings[key]} onBlur={e => { if (e.target.checkValidity() && e.target.value) void savePet({ [key]: e.target.valueAsNumber }) }} /></label>)}
          {garden && <>
            <label>加餐门槛 ¥ <input type="number" min={0} max={100_000_000} step={1} title="设为 0 时仅按涨幅判断"
              className="ml-1 w-16 rounded border border-border bg-surface" key={petSettings.feast_gain}
              defaultValue={petSettings.feast_gain ?? 200}
              onBlur={e => { if (e.target.checkValidity() && e.target.value) void savePet({ feast_gain: e.target.valueAsNumber }) }} /></label>
            {!personalMode && <label>上证关口 <input type="number" min={100} max={100_000} step={1} className="ml-1 w-16 rounded border border-border bg-surface"
              key={petSettings.defense_point} defaultValue={petSettings.defense_point ?? 3000}
              onBlur={e => { if (e.target.checkValidity() && e.target.value) void savePet({ defense_point: e.target.valueAsNumber }) }} /></label>}
          </>}
          <label><input type="checkbox" checked={petSettings.pet_dnd} onChange={e => void savePet({ pet_dnd: e.target.checked })} /> 专注静默</label>
          <label><input type="checkbox" checked={petSettings.show_quote_pill} onChange={e => void savePet({ show_quote_pill: e.target.checked })} /> 行情胶囊</label>
          {!personalMode && <label><input type="checkbox" checked={petSettings.market_alerts} onChange={e => void savePet({ market_alerts: e.target.checked })} /> 全市场异动</label>}
          {selectedSkin && GARDEN_IDLE_ACTIONS.some(slot => selectedSkin.actions[slot]) && <label className="col-span-2 flex items-center gap-2">
            {selectedSkin.id === DEFAULT_PET_SETTINGS.pet_id ? '播放花园动作' : '播放待机动作'}
            <select className="min-w-0 flex-1 rounded border border-border bg-surface" value="" onChange={e => void playGardenAction(e.target.value)}>
              <option value="">选择一个动作</option>
              <optgroup label={routineGroupLabel(selectedSkin.id)}>{GARDEN_ROUTINE_ACTIONS.filter(slot => selectedSkin.actions[slot])
                .map(slot => <option key={slot} value={slot}>{characterActionLabel(selectedSkin.id, slot) ?? GARDEN_IDLE_LABELS[slot]}</option>)}</optgroup>
              <optgroup label="2026 A 股梗">{GARDEN_STOCK_ACTIONS.filter(slot => selectedSkin.actions[slot])
                .map(slot => <option key={slot} value={slot}>{GARDEN_IDLE_LABELS[slot]}</option>)}</optgroup>
            </select>
          </label>}
        </div>}
      </div>}

      {layoutOpen && <section aria-label="横幅布局" className="desktop-watch-appearance flex min-h-0 flex-1 items-center gap-3 px-3 text-xs">
        <label className="flex items-center gap-2">
          <span className="text-muted">位置</span>
          <select aria-label="横幅停靠位置" value={tickerLayout.dock} className="h-7 rounded-btn border border-border/60 bg-surface px-1.5"
            onChange={event => void configureTicker(event.target.value as TickerDock, null, null)}>
            <option value="free">自由摆放</option>
            <option value="bottom-full">底部铺满</option>
            <option value="top">顶部居中</option>
            <option value="bottom">底部居中</option>
          </select>
        </label>
        {tickerLayout.dock !== 'bottom-full' && <div className="flex items-center gap-1" aria-label="横幅宽度">
          <button type="button" aria-label="少显示一项" title="少显示一项" className={ICON_BUTTON} disabled={columns <= 3}
            onClick={() => void configureTicker(null, -1, null)}><Minus size={14} /></button>
          <output className="min-w-16 text-center tabular-nums">{columns} 项宽</output>
          <button type="button" aria-label="多显示一项" title="多显示一项" className={ICON_BUTTON} disabled={columns >= tickerLayout.max_columns}
            onClick={() => void configureTicker(null, 1, null)}><Plus size={14} /></button>
        </div>}
      </section>}

      {appearance && <section aria-label="背景不透明度" className="desktop-watch-appearance shrink-0 space-y-1 px-3 py-2">
        <h2 className="text-[11px] font-medium leading-4 text-muted">背景不透明度</h2>
        {(isPet ? ['panel'] as const : isCompact ? ['panel', 'ball'] as const : ['ticker'] as const).map(kind => (
          <label key={kind} className="grid h-6 grid-cols-[52px_minmax(0,1fr)_36px] items-center gap-2 text-[11px]">
            <span>{SURFACE_LABELS[kind]}</span>
            <input type="range" min={25} max={100} step={1} value={opacityFor(kind)} className="desktop-watch-range w-full"
              aria-label={`${SURFACE_LABELS[kind]}背景不透明度`} aria-valuetext={`${opacityFor(kind)}%`}
              onChange={event => previewOpacity(kind, Number(event.target.value))}
              onBlur={() => void commitOpacity(kind)} />
            <output className="text-right font-mono text-muted">{opacityFor(kind)}%</output>
          </label>
        ))}
      </section>}

      {actionError && <div role="alert" className="absolute bottom-1 right-3 z-10 rounded-btn border border-border bg-surface px-2 py-1 text-xs text-warning">{actionError}</div>}

      {!isCompact && (appearance || layoutOpen) ? null : quotes.length && isCompact ? (
        <div ref={listRef} className="desktop-watch-list flex min-h-0 flex-1 flex-col overflow-y-auto px-1.5 py-1.5" aria-label="自选行情">
          {quotes.map(quote => <QuoteTile key={quote.symbol} quote={quote} now={now} fullWidth onOpen={() => openQuote(quote.symbol)} />)}
        </div>
      ) : quotes.length ? (
        <div className="desktop-watch-quote-row flex min-h-0 flex-1 items-center gap-0.5 px-1 py-1.5">
          <button type="button" aria-label="向左查看更多" className={`desktop-watch-page-arrow ${ICON_BUTTON} ${overflow ? '' : 'invisible'}`}
            disabled={page === 0} onClick={() => turnPage(-1)}><ChevronLeft size={14} /></button>
          <div ref={listRef} className="h-full max-h-16 min-w-0 flex-1 overflow-hidden" aria-label="自选行情">
            <div key={`${group ?? ''}:${pageSize}:${page}`} className="desktop-watch-page grid h-full divide-x divide-border/45"
              style={{ gridTemplateColumns: `repeat(${pageSize}, minmax(0, ${TICKER_QUOTE_WIDTH}px))` }} data-direction={direction.current}>
              {quotes.slice(page * pageSize, (page + 1) * pageSize).map(quote => (
                <QuoteTile key={quote.symbol} quote={quote} now={now} fullWidth={false} onOpen={() => openQuote(quote.symbol)} />
              ))}
            </div>
          </div>
          <button type="button" aria-label="向右查看更多" className={`desktop-watch-page-arrow ${ICON_BUTTON} ${overflow ? '' : 'invisible'}`}
            disabled={page === lastPage} onClick={() => turnPage(1)}><ChevronRight size={14} /></button>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 items-center justify-center gap-2 px-3 text-xs text-muted">
          <Activity size={15} className="shrink-0 text-accent" aria-hidden="true" />
          <span>{unauthorized ? '请登录 TSP 后查看行情' : visibleSnapshot.isError || personal.isError && !scopeKnown ? '名单暂不可用，正在重试' : !visibleSnapshot.data ? '正在读取盯盘行情…' : personalMode ? '暂无盯盘标的' : '这个分组暂无自选'}</span>
          {(unauthorized || visibleSnapshot.data && !visibleSnapshot.isError) && <button type="button" className="shrink-0 rounded-btn border border-border px-2 py-1 text-accent hover:border-accent/60" onClick={() => openMain(unauthorized, true)}>
            {unauthorized ? '打开登录' : '管理自选'}
          </button>}
        </div>
      )}
    </main>
  )
}
