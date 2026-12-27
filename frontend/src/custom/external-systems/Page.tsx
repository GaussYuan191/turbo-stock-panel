/**
 * 外部系统工作台页面（/external-systems）。
 *
 * 布局与性能策略:
 * - 左侧（可收起）: 网站卡片缩略图列表（默认轻量预览卡，可选开启错峰实时缩略图）
 * - 右侧: 类浏览器多页签工作区，采用 LRU 保活 iframe 栈（最多 `MAX_LIVE_TABS = 6` 个常驻，
 *   超出自动休眠，切换回来即时唤醒；禁止使用 `display: none` 避免 ECharts 等图表尺寸塌陷）
 * - 拆分 `BrowserToolbar` / `NewTabView` / `BrowserTabPane` 避免地址栏输入触发整页重渲染
 * - 页签会话持久化做 300ms 防抖；`proxyTokenSnapshot` 固定在页签上避免令牌刷新导致全部重载
 */
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  ArrowRight,
  BookmarkPlus,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  Globe,
  Link2,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RotateCw,
  Search,
  Settings2,
  Shield,
  X,
} from 'lucide-react'
import {
  api,
  type ExternalSystemEmbedMode,
  type ExternalSystemItem,
  type ExternalSystemSource,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { sanitizeExtUrl } from '@/components/dashboard/layout'
import { cn } from '@/lib/cn'
import { toast } from '@/components/Toast'
import { SiteFormDialog, type SiteFormValues } from '@/components/external-systems/SiteFormDialog'
import { SiteThumbnailCard } from './SiteThumbnailCard'

const TABS_STORAGE_KEY = 'tsp-external-systems-tabs-v1'
const LIVE_THUMB_KEY = 'tsp-external-systems-live-thumb-v2'
const MAX_OPEN_TABS = 12
const MAX_LIVE_TABS = 6

interface BrowserTab {
  id: string
  siteId?: string
  title: string
  url: string
  embedMode: ExternalSystemEmbedMode
  history: string[]
  historyIndex: number
  reloadKey: number
  lastUsedAt: number
  proxyTokenSnapshot?: string
  isNewTab?: boolean
}

interface StoredTabsState {
  tabs: BrowserTab[]
  activeTabId: string | null
}

function makeTabId(): string {
  return `tab_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`
}

function getHost(url: string): string {
  try {
    return new URL(url).hostname
  } catch {
    return url
  }
}

function normalizeAddressInput(raw: string): string | null {
  const s = raw.trim()
  if (!s) return null
  const candidate = /^https?:\/\//i.test(s) ? s : `https://${s}`
  return sanitizeExtUrl(candidate)
}

function loadStoredTabs(): StoredTabsState {
  try {
    const raw = localStorage.getItem(TABS_STORAGE_KEY)
    if (!raw) return { tabs: [], activeTabId: null }
    const parsed = JSON.parse(raw) as Partial<StoredTabsState>
    if (!Array.isArray(parsed.tabs)) return { tabs: [], activeTabId: null }
    const now = Date.now()
    const valid: BrowserTab[] = []
    for (const [idx, t] of parsed.tabs.slice(0, MAX_OPEN_TABS).entries()) {
      if (!t || typeof t !== 'object' || typeof t.id !== 'string') continue
      if (t.isNewTab) {
        valid.push({
          id: t.id,
          title: '新页签',
          url: '',
          embedMode: 'direct',
          history: [],
          historyIndex: -1,
          reloadKey: 0,
          lastUsedAt: typeof t.lastUsedAt === 'number' ? t.lastUsedAt : now - idx,
          isNewTab: true,
        })
        continue
      }
      const cleanUrl = typeof t.url === 'string' ? sanitizeExtUrl(t.url) : null
      if (!cleanUrl) continue
      const hist = Array.isArray(t.history)
        ? t.history.map(h => (typeof h === 'string' ? sanitizeExtUrl(h) : null)).filter((h): h is string => Boolean(h))
        : [cleanUrl]
      const safeHistory = hist.length > 0 ? hist : [cleanUrl]
      const safeIdx =
        typeof t.historyIndex === 'number' && t.historyIndex >= 0 && t.historyIndex < safeHistory.length
          ? t.historyIndex
          : safeHistory.length - 1
      valid.push({
        id: t.id,
        siteId: typeof t.siteId === 'string' ? t.siteId : undefined,
        title: typeof t.title === 'string' && t.title.trim() ? t.title.trim().slice(0, 60) : getHost(cleanUrl),
        url: cleanUrl,
        embedMode: t.embedMode === 'proxy' ? 'proxy' : 'direct',
        history: safeHistory,
        historyIndex: safeIdx,
        reloadKey: 0,
        lastUsedAt: typeof t.lastUsedAt === 'number' ? t.lastUsedAt : now - idx,
      })
    }
    const activeTabId =
      typeof parsed.activeTabId === 'string' && valid.some(t => t.id === parsed.activeTabId)
        ? parsed.activeTabId
        : (valid[0]?.id ?? null)
    return { tabs: valid, activeTabId }
  } catch {
    return { tabs: [], activeTabId: null }
  }
}

// ===== 拆分工具栏（局部输入状态避免打字触发整页重渲染） =====

const BrowserToolbar = memo(function BrowserToolbar({
  tab,
  onHistoryStep,
  onReload,
  onNavigate,
  onToggleMode,
  onBookmark,
  onDuplicate,
}: {
  tab: BrowserTab
  onHistoryStep: (tabId: string, delta: -1 | 1) => void
  onReload: (tabId: string) => void
  onNavigate: (tabId: string, rawUrl: string) => void
  onToggleMode: (tabId: string) => void
  onBookmark: (tab: BrowserTab) => void
  onDuplicate: (tab: BrowserTab) => void
}) {
  const [addressDraft, setAddressDraft] = useState(tab.url)
  useEffect(() => {
    setAddressDraft(tab.url)
  }, [tab.id, tab.url])

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = normalizeAddressInput(addressDraft)
    if (!clean) {
      toast('请输入合法的 http/https 外部网址', 'error')
      return
    }
    onNavigate(tab.id, clean)
  }

  return (
    <div className="flex shrink-0 items-center gap-1.5 border-b border-border/80 bg-surface/50 px-2.5 py-1.5">
      <button
        type="button"
        onClick={() => onHistoryStep(tab.id, -1)}
        disabled={tab.historyIndex <= 0}
        title="后退"
        aria-label="后退"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-btn text-secondary hover:bg-elevated hover:text-foreground disabled:opacity-30"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
      </button>
      <button
        type="button"
        onClick={() => onHistoryStep(tab.id, 1)}
        disabled={tab.historyIndex >= tab.history.length - 1}
        title="前进"
        aria-label="前进"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-btn text-secondary hover:bg-elevated hover:text-foreground disabled:opacity-30"
      >
        <ArrowRight className="h-3.5 w-3.5" />
      </button>
      <button
        type="button"
        onClick={() => onReload(tab.id)}
        title="刷新当前页签"
        aria-label="刷新当前页签"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-btn text-secondary hover:bg-elevated hover:text-foreground"
      >
        <RotateCw className="h-3.5 w-3.5" />
      </button>

      <form onSubmit={handleSubmit} className="min-w-0 flex-1">
        <input
          value={addressDraft}
          onChange={e => setAddressDraft(e.target.value)}
          aria-label="地址栏"
          placeholder="输入外部网址后按回车访问…"
          className="h-7 w-full rounded-input border border-border bg-base px-2.5 font-mono text-[11px] text-foreground focus:border-accent/60 focus:outline-none"
        />
      </form>

      <button
        type="button"
        onClick={() => onToggleMode(tab.id)}
        title={
          tab.embedMode === 'proxy'
            ? '当前：页签接管模式（站内链接跳转自动在右侧新页签打开）。点击切回直连模式'
            : '当前：直连模式（保留目标站登录态）。若站内跳出新窗口或白屏禁嵌，点击切换页签接管模式'
        }
        className={cn(
          'inline-flex h-7 shrink-0 items-center gap-1 rounded-btn border px-2 text-[11px] font-medium transition-colors',
          tab.embedMode === 'proxy'
            ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
            : 'border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground',
        )}
      >
        {tab.embedMode === 'proxy' ? (
          <>
            <Shield className="h-3 w-3" />
            接管
          </>
        ) : (
          <>
            <Link2 className="h-3 w-3" />
            直连
          </>
        )}
      </button>

      <button
        type="button"
        onClick={() => onBookmark(tab)}
        title="将当前页签收藏到左侧外部网站列表"
        aria-label="收藏当前页签"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-btn border border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground"
      >
        <BookmarkPlus className="h-3.5 w-3.5" />
      </button>
      <button
        type="button"
        onClick={() => onDuplicate(tab)}
        title="复制当前页签"
        aria-label="复制当前页签"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-btn border border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground"
      >
        <Copy className="h-3.5 w-3.5" />
      </button>
      <a
        href={tab.url}
        target="_blank"
        rel="noopener noreferrer"
        title="在系统浏览器新窗口打开"
        aria-label="新窗口打开"
        className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-btn border border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground"
      >
        <ExternalLink className="h-3.5 w-3.5" />
      </a>
    </div>
  )
})

// ===== 拆分新页签快速启动视图 =====

const NewTabView = memo(function NewTabView({
  tabId,
  items,
  onOpenUrl,
  onOpenSite,
}: {
  tabId: string
  items: readonly ExternalSystemItem[]
  onOpenUrl: (tabId: string, url: string) => void
  onOpenSite: (tabId: string, site: ExternalSystemItem) => void
}) {
  const [urlDraft, setUrlDraft] = useState('')

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const clean = normalizeAddressInput(urlDraft)
    if (!clean) {
      toast('请输入合法的 http/https 外部网址', 'error')
      return
    }
    onOpenUrl(tabId, clean)
    setUrlDraft('')
  }

  return (
    <div className="flex h-full flex-col overflow-y-auto p-6 sm:p-10">
      <div className="mx-auto w-full max-w-2xl">
        <div className="mb-2 flex items-center gap-2 text-base font-semibold text-foreground">
          <Globe className="h-5 w-5 text-accent" />
          新建浏览器页签
        </div>
        <p className="mb-4 text-xs text-muted">
          输入任意外部 http(s) 网址回车打开，或从下方快速启动已配置站点。
        </p>
        <form onSubmit={handleSubmit} className="mb-8 flex gap-2">
          <input
            value={urlDraft}
            onChange={e => setUrlDraft(e.target.value)}
            placeholder="https://..."
            className="h-10 min-w-0 flex-1 rounded-input border border-border bg-surface px-3.5 font-mono text-xs text-foreground placeholder:text-muted/50 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
          />
          <button
            type="submit"
            className="inline-flex h-10 shrink-0 items-center rounded-btn bg-accent px-4 text-xs font-medium text-white hover:opacity-90"
          >
            打开
          </button>
        </form>

        <div className="mb-3 text-xs font-medium text-secondary">快速启动</div>
        <div className="grid gap-3 sm:grid-cols-2">
          {items.map(site => (
            <button
              key={site.id}
              type="button"
              onClick={() => onOpenSite(tabId, site)}
              className="flex items-center gap-3 rounded-card border border-border bg-surface p-3 text-left transition-colors hover:border-accent/45 hover:bg-elevated/40"
            >
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-base text-xs font-bold text-accent">
                {(site.title || 'W').slice(0, 1).toUpperCase()}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5">
                  <span className="truncate text-xs font-medium text-foreground">
                    {site.title}
                  </span>
                  <span className="shrink-0 rounded bg-elevated px-1 py-0.5 text-[9px] text-muted">
                    {site.source === 'builtin' ? '内置' : '自定义'}
                  </span>
                </div>
                <div className="mt-0.5 truncate font-mono text-[10px] text-muted">
                  {getHost(site.url)}
                </div>
              </div>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
})

// ===== 拆分保活页签容器 =====

const BrowserTabPane = memo(function BrowserTabPane({
  tab,
  active,
  mounted,
  proxyToken,
  items,
  registerIframe,
  onNewTabOpenUrl,
  onNewTabOpenSite,
}: {
  tab: BrowserTab
  active: boolean
  mounted: boolean
  proxyToken: string
  items: readonly ExternalSystemItem[]
  registerIframe: (tabId: string, el: HTMLIFrameElement | null) => void
  onNewTabOpenUrl: (tabId: string, url: string) => void
  onNewTabOpenSite: (tabId: string, site: ExternalSystemItem) => void
}) {
  const effectiveToken = tab.proxyTokenSnapshot || proxyToken
  const src = useMemo(() => {
    if (tab.isNewTab || !tab.url) return ''
    if (tab.embedMode === 'proxy') {
      if (!effectiveToken) return ''
      return `/api/external-systems/proxy?url=${encodeURIComponent(tab.url)}&t=${encodeURIComponent(effectiveToken)}&tab=${encodeURIComponent(tab.id)}`
    }
    return tab.url
  }, [tab.isNewTab, tab.url, tab.embedMode, tab.id, effectiveToken])

  return (
    <div
      className={cn(
        'absolute inset-0 flex flex-col bg-base [contain:layout_style_paint]',
        active
          ? 'visible z-10 opacity-100'
          : 'pointer-events-none invisible z-0 opacity-0',
      )}
    >
      {tab.isNewTab ? (
        <NewTabView
          tabId={tab.id}
          items={items}
          onOpenUrl={onNewTabOpenUrl}
          onOpenSite={onNewTabOpenSite}
        />
      ) : !mounted ? (
        <div className="flex h-full items-center justify-center text-xs text-muted">
          页签已休眠，切换至此页签时自动恢复
        </div>
      ) : tab.embedMode === 'proxy' && !effectiveToken ? (
        <div className="flex h-full items-center justify-center text-xs text-muted">
          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          正在初始化页签接管会话…
        </div>
      ) : (
        <iframe
          key={`${tab.id}_${tab.reloadKey}_${tab.embedMode}`}
          ref={el => registerIframe(tab.id, el)}
          src={src}
          title={tab.title}
          referrerPolicy="no-referrer"
          sandbox={
            tab.embedMode === 'proxy'
              ? 'allow-scripts allow-forms allow-popups allow-downloads'
              : 'allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-forms allow-downloads'
          }
          className="h-full w-full border-0 bg-white"
        />
      )}
    </div>
  )
})

// ===== 主页面 =====

export function ExternalSystemsPage() {
  const qc = useQueryClient()

  const { data, isLoading } = useQuery({
    queryKey: QK.externalSystems,
    queryFn: () => api.externalSystemsList({ includeDisabled: false }),
    staleTime: 30_000,
  })
  const items = useMemo(() => data?.items ?? [], [data?.items])
  const presetCategories = data?.categories ?? []

  const { data: tokenData } = useQuery({
    queryKey: QK.externalSystemsProxyToken,
    queryFn: api.externalSystemsProxyToken,
    staleTime: 10 * 60 * 60 * 1000,
    refetchInterval: 10 * 60 * 60 * 1000,
    refetchOnWindowFocus: false,
    retry: 1,
  })
  const proxyToken = tokenData?.token ?? ''
  const proxyTokenRef = useRef(proxyToken)
  proxyTokenRef.current = proxyToken

  // ===== 左侧栏状态（实时缩略图默认关闭，按需开启） =====
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [sourceFilter, setSourceFilter] = useState<'all' | ExternalSystemSource>('all')
  const [categoryFilter, setCategoryFilter] = useState<string>('全部')
  const [searchText, setSearchText] = useState('')
  const [liveThumbEnabled, setLiveThumbEnabled] = useState(() => {
    try {
      return localStorage.getItem(LIVE_THUMB_KEY) === '1'
    } catch {
      return false
    }
  })

  const toggleLiveThumb = () => {
    setLiveThumbEnabled(prev => {
      const next = !prev
      try {
        localStorage.setItem(LIVE_THUMB_KEY, next ? '1' : '0')
      } catch {
        // ignore
      }
      return next
    })
  }

  const availableCategories = useMemo(() => {
    const set = new Set<string>(['全部'])
    for (const it of items) {
      if (it.category) set.add(it.category)
    }
    return [...set]
  }, [items])

  const filteredItems = useMemo(() => {
    const q = searchText.trim().toLowerCase()
    return items.filter(it => {
      if (sourceFilter !== 'all' && it.source !== sourceFilter) return false
      if (categoryFilter !== '全部' && it.category !== categoryFilter) return false
      if (!q) return true
      return (
        it.title.toLowerCase().includes(q) ||
        it.url.toLowerCase().includes(q) ||
        it.category.toLowerCase().includes(q) ||
        (it.description || '').toLowerCase().includes(q)
      )
    })
  }, [items, sourceFilter, categoryFilter, searchText])

  // ===== 多页签浏览器状态 =====
  const initialStored = useMemo(() => loadStoredTabs(), [])
  const [tabs, setTabs] = useState<BrowserTab[]>(initialStored.tabs)
  const [activeTabId, setActiveTabId] = useState<string | null>(initialStored.activeTabId)
  const tabsRef = useRef(tabs)
  tabsRef.current = tabs
  const iframeRefs = useRef<Record<string, HTMLIFrameElement | null>>({})
  const autoOpenedRef = useRef(false)

  const registerIframe = useCallback((tabId: string, el: HTMLIFrameElement | null) => {
    if (el) iframeRefs.current[tabId] = el
    else delete iframeRefs.current[tabId]
  }, [])

  // 当代理令牌首次就绪时，给尚无快照的代理页签固化令牌，防止后续令牌刷新触发全部 iframe 重载
  useEffect(() => {
    if (!proxyToken) return
    setTabs(prev => {
      let changed = false
      const next = prev.map(t => {
        if (!t.isNewTab && t.embedMode === 'proxy' && !t.proxyTokenSnapshot) {
          changed = true
          return { ...t, proxyTokenSnapshot: proxyToken }
        }
        return t
      })
      return changed ? next : prev
    })
  }, [proxyToken])

  // 300ms 防抖持久化页签会话
  useEffect(() => {
    const timer = window.setTimeout(() => {
      try {
        const payload: StoredTabsState = {
          tabs: tabs.slice(0, MAX_OPEN_TABS).map(t => ({
            ...t,
            reloadKey: 0,
            proxyTokenSnapshot: undefined,
          })),
          activeTabId,
        }
        localStorage.setItem(TABS_STORAGE_KEY, JSON.stringify(payload))
      } catch {
        // ignore storage quota
      }
    }, 300)
    return () => window.clearTimeout(timer)
  }, [tabs, activeTabId])

  // 首次进入且无历史页签时，自动打开首个启用站点
  useEffect(() => {
    if (autoOpenedRef.current || isLoading || items.length === 0) return
    if (tabs.length > 0) {
      autoOpenedRef.current = true
      return
    }
    autoOpenedRef.current = true
    const first = items[0]
    const tab: BrowserTab = {
      id: makeTabId(),
      siteId: first.id,
      title: first.title,
      url: first.url,
      embedMode: first.embed_mode,
      history: [first.url],
      historyIndex: 0,
      reloadKey: 0,
      lastUsedAt: Date.now(),
      proxyTokenSnapshot: first.embed_mode === 'proxy' && proxyTokenRef.current ? proxyTokenRef.current : undefined,
    }
    setTabs([tab])
    setActiveTabId(tab.id)
  }, [isLoading, items, tabs.length])

  const activeTab = useMemo(
    () => tabs.find(t => t.id === activeTabId) ?? tabs[0] ?? null,
    [tabs, activeTabId],
  )

  // LRU 保活集合：仅保留最近使用的 MAX_LIVE_TABS 个页签 iframe 常驻
  const mountedTabIds = useMemo(() => {
    const set = new Set<string>()
    if (activeTab?.id) set.add(activeTab.id)
    const sorted = [...tabs]
      .filter(t => !t.isNewTab)
      .sort((a, b) => (b.lastUsedAt || 0) - (a.lastUsedAt || 0))
    for (const t of sorted) {
      if (set.size >= MAX_LIVE_TABS) break
      set.add(t.id)
    }
    return set
  }, [tabs, activeTab?.id])

  const openTabCountBySite = useMemo(() => {
    const map = new Map<string, number>()
    for (const t of tabs) {
      if (t.siteId) map.set(t.siteId, (map.get(t.siteId) ?? 0) + 1)
    }
    return map
  }, [tabs])

  const focusTab = useCallback((tabId: string) => {
    const now = Date.now()
    setActiveTabId(tabId)
    setTabs(prev => prev.map(t => (t.id === tabId ? { ...t, lastUsedAt: now } : t)))
  }, [])

  const openUrlInNewTab = useCallback(
    (rawUrl: string, opts?: { title?: string; siteId?: string; embedMode?: ExternalSystemEmbedMode; silent?: boolean }) => {
      const clean = sanitizeExtUrl(rawUrl)
      if (!clean) {
        toast('仅支持 http/https 外部网址，且不能指向本站地址', 'error')
        return
      }
      const id = makeTabId()
      const embedMode = opts?.embedMode ?? 'proxy'
      const newTab: BrowserTab = {
        id,
        siteId: opts?.siteId,
        title: (opts?.title || '').trim().slice(0, 60) || getHost(clean),
        url: clean,
        embedMode,
        history: [clean],
        historyIndex: 0,
        reloadKey: 0,
        lastUsedAt: Date.now(),
        proxyTokenSnapshot: embedMode === 'proxy' && proxyTokenRef.current ? proxyTokenRef.current : undefined,
      }
      setTabs(prev => {
        if (prev.length >= MAX_OPEN_TABS) {
          toast(`最多同时打开 ${MAX_OPEN_TABS} 个页签，已自动关闭最早页签`)
          return [...prev.slice(1), newTab]
        }
        return [...prev, newTab]
      })
      setActiveTabId(id)
      if (!opts?.silent) {
        toast(`已在新页签打开: ${newTab.title}`)
      }
    },
    [],
  )

  // 通过 tabsRef 保持回调引用稳定，确保 React.memo 左侧卡片不会因页签切换而全部重渲染
  const handleOpenSite = useCallback(
    (item: ExternalSystemItem) => {
      const existing = tabsRef.current.find(t => t.siteId === item.id)
      if (existing) {
        focusTab(existing.id)
        return
      }
      openUrlInNewTab(item.url, {
        title: item.title,
        siteId: item.id,
        embedMode: item.embed_mode,
        silent: true,
      })
    },
    [focusTab, openUrlInNewTab],
  )

  const handleOpenSiteInNewTab = useCallback(
    (item: ExternalSystemItem) => {
      openUrlInNewTab(item.url, {
        title: item.title,
        siteId: item.id,
        embedMode: item.embed_mode,
        silent: true,
      })
    },
    [openUrlInNewTab],
  )

  const handleAddBlankTab = useCallback(() => {
    const id = makeTabId()
    const tab: BrowserTab = {
      id,
      title: '新页签',
      url: '',
      embedMode: 'direct',
      history: [],
      historyIndex: -1,
      reloadKey: 0,
      lastUsedAt: Date.now(),
      isNewTab: true,
    }
    setTabs(prev => (prev.length >= MAX_OPEN_TABS ? [...prev.slice(1), tab] : [...prev, tab]))
    setActiveTabId(id)
  }, [])

  const handleCloseTab = useCallback((tabId: string) => {
    delete iframeRefs.current[tabId]
    setTabs(prev => {
      const idx = prev.findIndex(t => t.id === tabId)
      if (idx < 0) return prev
      const next = prev.filter(t => t.id !== tabId)
      setActiveTabId(curr => {
        if (curr !== tabId) return curr
        if (next.length === 0) return null
        return next[Math.min(idx, next.length - 1)].id
      })
      return next
    })
  }, [])

  const handleCloseOtherTabs = useCallback(() => {
    if (!activeTab) return
    setTabs([activeTab])
    setActiveTabId(activeTab.id)
  }, [activeTab])

  const navigateTab = useCallback((tabId: string, rawUrl: string, title?: string) => {
    const clean = sanitizeExtUrl(rawUrl)
    if (!clean) {
      toast('仅支持 http/https 外部网址，且不能指向本站地址', 'error')
      return
    }
    const now = Date.now()
    setTabs(prev =>
      prev.map(t => {
        if (t.id !== tabId) return t
        if (t.isNewTab) {
          return {
            ...t,
            isNewTab: false,
            url: clean,
            title: (title || '').trim().slice(0, 60) || getHost(clean),
            history: [clean],
            historyIndex: 0,
            reloadKey: t.reloadKey + 1,
            lastUsedAt: now,
            proxyTokenSnapshot: t.embedMode === 'proxy' && proxyTokenRef.current ? proxyTokenRef.current : undefined,
          }
        }
        const base = t.history.slice(0, t.historyIndex + 1)
        const nextHistory = base[base.length - 1] === clean ? base : [...base, clean].slice(-30)
        return {
          ...t,
          url: clean,
          title: (title || '').trim().slice(0, 60) || t.title || getHost(clean),
          history: nextHistory,
          historyIndex: nextHistory.length - 1,
          reloadKey: t.reloadKey + 1,
          lastUsedAt: now,
        }
      }),
    )
  }, [])

  const handleNewTabOpenUrl = useCallback((tabId: string, cleanUrl: string) => {
    const now = Date.now()
    setTabs(prev =>
      prev.map(t =>
        t.id === tabId
          ? {
              ...t,
              isNewTab: false,
              url: cleanUrl,
              title: getHost(cleanUrl),
              embedMode: 'proxy',
              history: [cleanUrl],
              historyIndex: 0,
              reloadKey: t.reloadKey + 1,
              lastUsedAt: now,
              proxyTokenSnapshot: proxyTokenRef.current || undefined,
            }
          : t,
      ),
    )
  }, [])

  const handleNewTabOpenSite = useCallback((tabId: string, site: ExternalSystemItem) => {
    const now = Date.now()
    setTabs(prev =>
      prev.map(t =>
        t.id === tabId
          ? {
              ...t,
              isNewTab: false,
              siteId: site.id,
              title: site.title,
              url: site.url,
              embedMode: site.embed_mode,
              history: [site.url],
              historyIndex: 0,
              reloadKey: t.reloadKey + 1,
              lastUsedAt: now,
              proxyTokenSnapshot: site.embed_mode === 'proxy' && proxyTokenRef.current ? proxyTokenRef.current : undefined,
            }
          : t,
      ),
    )
  }, [])

  const handleHistoryStep = useCallback((tabId: string, delta: -1 | 1) => {
    const now = Date.now()
    setTabs(prev =>
      prev.map(t => {
        if (t.id !== tabId || t.isNewTab) return t
        const nextIdx = t.historyIndex + delta
        if (nextIdx < 0 || nextIdx >= t.history.length) return t
        return {
          ...t,
          url: t.history[nextIdx],
          historyIndex: nextIdx,
          reloadKey: t.reloadKey + 1,
          lastUsedAt: now,
        }
      }),
    )
  }, [])

  const handleReloadTab = useCallback((tabId: string) => {
    setTabs(prev =>
      prev.map(t =>
        t.id === tabId
          ? {
              ...t,
              reloadKey: t.reloadKey + 1,
              proxyTokenSnapshot:
                t.embedMode === 'proxy' && proxyTokenRef.current
                  ? proxyTokenRef.current
                  : t.proxyTokenSnapshot,
            }
          : t,
      ),
    )
  }, [])

  const handleToggleTabMode = useCallback((tabId: string) => {
    setTabs(prev =>
      prev.map(t => {
        if (t.id !== tabId || t.isNewTab) return t
        const nextMode: ExternalSystemEmbedMode = t.embedMode === 'proxy' ? 'direct' : 'proxy'
        toast(
          nextMode === 'proxy'
            ? '已切换为「页签接管模式」，站内跳出链接将在右侧新页签打开'
            : '已切换为「直连模式」，保留目标站原始会话',
        )
        return {
          ...t,
          embedMode: nextMode,
          reloadKey: t.reloadKey + 1,
          proxyTokenSnapshot: nextMode === 'proxy' && proxyTokenRef.current ? proxyTokenRef.current : undefined,
        }
      }),
    )
  }, [])

  const handleDuplicateTab = useCallback(
    (tab: BrowserTab) => {
      if (tab.isNewTab || !tab.url) return
      openUrlInNewTab(tab.url, {
        title: tab.title,
        siteId: tab.siteId,
        embedMode: tab.embedMode,
        silent: true,
      })
    },
    [openUrlInNewTab],
  )

  // ===== 监听 iframe 桥接 postMessage（拦截新页签跳转 / 导航 / 标题同步） =====
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      const msg = event.data
      if (!msg || typeof msg !== 'object' || msg.__tspExt !== 1) return

      let senderTabId: string | null = null
      for (const [tid, el] of Object.entries(iframeRefs.current)) {
        if (el && el.contentWindow && el.contentWindow === event.source) {
          senderTabId = tid
          break
        }
      }
      if (!senderTabId) return

      const msgType = String(msg.type || '')
      if (msgType === 'open-tab' && typeof msg.url === 'string') {
        openUrlInNewTab(msg.url, {
          title: typeof msg.title === 'string' ? msg.title : undefined,
          embedMode: 'proxy',
        })
      } else if (msgType === 'navigate' && typeof msg.url === 'string') {
        navigateTab(
          senderTabId,
          msg.url,
          typeof msg.title === 'string' ? msg.title : undefined,
        )
      } else if (msgType === 'title' && typeof msg.title === 'string' && msg.title.trim()) {
        const nextTitle = msg.title.trim().slice(0, 60)
        setTabs(prev => prev.map(t => (t.id === senderTabId ? { ...t, title: nextTitle } : t)))
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [openUrlInNewTab, navigateTab])

  // ===== 新增 / 编辑 / 删除站点弹窗与变更 =====
  const [dialogOpen, setDialogOpen] = useState(false)
  const [dialogMode, setDialogMode] = useState<'create' | 'edit'>('create')
  const [editingItem, setEditingItem] = useState<ExternalSystemItem | null>(null)
  const [dialogDefaults, setDialogDefaults] = useState<{
    url?: string
    title?: string
    embedMode?: ExternalSystemEmbedMode
  }>({})

  const invalidate = () => qc.invalidateQueries({ queryKey: QK.externalSystems })

  const createMutation = useMutation({
    mutationFn: (values: SiteFormValues) => api.externalSystemsCreate(values),
    onSuccess: res => {
      toast(`已添加「${res.item.title}」`, 'success')
      setDialogOpen(false)
      invalidate()
      openUrlInNewTab(res.item.url, {
        title: res.item.title,
        siteId: res.item.id,
        embedMode: res.item.embed_mode,
        silent: true,
      })
    },
    onError: (e: Error) => toast(e.message || '添加失败', 'error'),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<SiteFormValues> }) =>
      api.externalSystemsUpdate(id, patch),
    onSuccess: res => {
      toast(`已更新「${res.item.title}」`, 'success')
      setDialogOpen(false)
      setEditingItem(null)
      invalidate()
    },
    onError: (e: Error) => toast(e.message || '保存失败', 'error'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.externalSystemsDelete(id),
    onSuccess: (_res, deletedId) => {
      toast('已删除外部网站', 'success')
      invalidate()
      setTabs(prev => prev.map(t => (t.siteId === deletedId ? { ...t, siteId: undefined } : t)))
    },
    onError: (e: Error) => toast(e.message || '删除失败', 'error'),
  })

  const openCreateDialog = useCallback(() => {
    setDialogMode('create')
    setEditingItem(null)
    setDialogDefaults({ embedMode: 'direct' })
    setDialogOpen(true)
  }, [])

  const openBookmarkDialog = useCallback((tab: BrowserTab) => {
    setDialogMode('create')
    setEditingItem(null)
    setDialogDefaults({
      url: tab.url,
      title: tab.title,
      embedMode: tab.embedMode,
    })
    setDialogOpen(true)
  }, [])

  const openEditDialog = useCallback((item: ExternalSystemItem) => {
    setDialogMode('edit')
    setEditingItem(item)
    setDialogDefaults({})
    setDialogOpen(true)
  }, [])

  const handleDeleteCard = useCallback((target: ExternalSystemItem) => {
    deleteMutation.mutate(target.id)
  }, [deleteMutation])

  const handleDialogSubmit = async (values: SiteFormValues) => {
    if (dialogMode === 'edit' && editingItem) {
      await updateMutation.mutateAsync({ id: editingItem.id, patch: values })
    } else {
      await createMutation.mutateAsync(values)
    }
  }

  return (
    <div className="flex h-full min-h-[calc(100vh-1px)] flex-col overflow-hidden bg-base">
      {/* 顶部标题条 */}
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-border bg-surface/90 px-4 py-2.5 backdrop-blur-xs">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            onClick={() => setSidebarOpen(v => !v)}
            title={sidebarOpen ? '收起网站卡片栏' : '展开网站卡片栏'}
            aria-label={sidebarOpen ? '收起网站卡片栏' : '展开网站卡片栏'}
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-btn border border-border bg-base text-secondary transition-colors hover:border-accent/40 hover:text-foreground"
          >
            {sidebarOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
          </button>
          <div className="flex min-w-0 items-center gap-2">
            <Globe className="h-4 w-4 shrink-0 text-accent" />
            <h1 className="truncate text-sm font-semibold text-foreground">外部系统</h1>
            <span className="hidden rounded-full border border-border bg-base px-2 py-0.5 text-[10px] text-muted sm:inline-flex">
              {items.length} 个站点 · {tabs.length} 个页签
            </span>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={toggleLiveThumb}
            title={liveThumbEnabled ? '关闭实时网页缩略图以节省内存' : '开启左侧实时网页缩略图预览（最多 3 个，跳过当前浏览页）'}
            className={cn(
              'hidden h-8 items-center gap-1.5 rounded-btn border px-2.5 text-xs transition-colors sm:inline-flex',
              liveThumbEnabled
                ? 'border-accent/40 bg-accent/10 text-accent'
                : 'border-border bg-base text-secondary hover:text-foreground',
            )}
          >
            {liveThumbEnabled ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
            实时缩略图
          </button>
          <button
            type="button"
            onClick={openCreateDialog}
            className="inline-flex h-8 items-center gap-1 rounded-btn bg-accent px-3 text-xs font-medium text-white transition-opacity hover:opacity-90"
          >
            <Plus className="h-3.5 w-3.5" />
            添加网站
          </button>
          <Link
            to="/settings?tab=external-systems"
            className="inline-flex h-8 items-center gap-1 rounded-btn border border-border bg-elevated px-2.5 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground"
            title="前往设置管理内置与自定义外部链接"
          >
            <Settings2 className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">内置配置</span>
          </Link>
        </div>
      </header>

      {/* 主体左右分栏 */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* 左侧网站缩略图卡片栏 */}
        {sidebarOpen && (
          <aside className="flex w-[284px] shrink-0 flex-col border-r border-border bg-surface/55">
            <div className="shrink-0 space-y-2 border-b border-border/70 p-2.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                <input
                  value={searchText}
                  onChange={e => setSearchText(e.target.value)}
                  placeholder="搜索网站、域名或分类…"
                  className="h-8 w-full rounded-input border border-border bg-base pl-8 pr-2.5 text-xs text-foreground placeholder:text-muted/50 focus:border-accent/50 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-3 gap-0.5 rounded-lg border border-border bg-base p-0.5">
                {(
                  [
                    { key: 'all', label: '全部' },
                    { key: 'builtin', label: '内置' },
                    { key: 'custom', label: '自定义' },
                  ] as const
                ).map(seg => (
                  <button
                    key={seg.key}
                    type="button"
                    onClick={() => setSourceFilter(seg.key)}
                    className={cn(
                      'rounded-md py-1 text-[11px] transition-colors',
                      sourceFilter === seg.key
                        ? 'bg-accent/15 font-medium text-accent'
                        : 'text-secondary hover:text-foreground',
                    )}
                  >
                    {seg.label}
                  </button>
                ))}
              </div>

              {availableCategories.length > 2 && (
                <div className="flex gap-1 overflow-x-auto pb-0.5">
                  {availableCategories.map(cat => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setCategoryFilter(cat)}
                      className={cn(
                        'shrink-0 rounded-full border px-2 py-0.5 text-[10px] transition-colors',
                        categoryFilter === cat
                          ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                          : 'border-border bg-base text-muted hover:text-foreground',
                      )}
                    >
                      {cat}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-2.5">
              {isLoading ? (
                <div className="flex items-center justify-center py-10 text-xs text-muted">
                  <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                  加载中…
                </div>
              ) : filteredItems.length === 0 ? (
                <div className="rounded-lg border border-dashed border-border px-3 py-8 text-center">
                  <Globe className="mx-auto mb-2 h-6 w-6 text-muted/40" />
                  <div className="text-xs text-muted">没有匹配的外部网站</div>
                  <button
                    type="button"
                    onClick={openCreateDialog}
                    className="mt-3 inline-flex items-center gap-1 rounded-btn bg-accent/15 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/25"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    添加网站
                  </button>
                </div>
              ) : (
                filteredItems.map((item, idx) => (
                  <SiteThumbnailCard
                    key={item.id}
                    item={item}
                    index={idx}
                    isActive={activeTab?.siteId === item.id}
                    openTabCount={openTabCountBySite.get(item.id) ?? 0}
                    liveThumbEnabled={liveThumbEnabled}
                    skipLivePreview={activeTab?.siteId === item.id}
                    proxyToken={proxyToken}
                    onOpen={handleOpenSite}
                    onOpenNewTab={handleOpenSiteInNewTab}
                    onEdit={openEditDialog}
                    onDelete={handleDeleteCard}
                  />
                ))
              )}
            </div>
          </aside>
        )}

        {/* 右侧类浏览器多页签工作区 */}
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden bg-base">
          {/* 页签栏 */}
          <div className="flex h-10 shrink-0 items-center gap-1 border-b border-border bg-surface/80 px-2">
            <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto py-1">
              {tabs.map(tab => {
                const active = activeTab?.id === tab.id
                const hibernated = !tab.isNewTab && !mountedTabIds.has(tab.id)
                return (
                  <div
                    key={tab.id}
                    role="tab"
                    aria-selected={active}
                    tabIndex={0}
                    onClick={() => focusTab(tab.id)}
                    onAuxClick={e => {
                      if (e.button === 1) {
                        e.preventDefault()
                        handleCloseTab(tab.id)
                      }
                    }}
                    onKeyDown={e => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        focusTab(tab.id)
                      }
                    }}
                    className={cn(
                      'group flex h-7 max-w-[200px] min-w-[100px] shrink-0 cursor-pointer items-center gap-1.5 rounded-md border px-2 text-xs transition-colors',
                      active
                        ? 'border-accent/45 bg-base text-foreground shadow-xs'
                        : 'border-transparent bg-elevated/45 text-secondary hover:border-border hover:text-foreground',
                      hibernated && 'opacity-70',
                    )}
                    title={hibernated ? `${tab.title}（已休眠）` : tab.url || tab.title}
                  >
                    {tab.isNewTab ? (
                      <Plus className="h-3 w-3 shrink-0 text-accent" />
                    ) : tab.embedMode === 'proxy' ? (
                      <Shield className="h-3 w-3 shrink-0 text-emerald-500" />
                    ) : (
                      <Globe className="h-3 w-3 shrink-0 text-muted" />
                    )}
                    <span className="min-w-0 flex-1 truncate">{tab.title}</span>
                    {hibernated && (
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-muted/60" title="休眠中" />
                    )}
                    <button
                      type="button"
                      onClick={e => {
                        e.stopPropagation()
                        handleCloseTab(tab.id)
                      }}
                      aria-label={`关闭页签 ${tab.title}`}
                      className="rounded p-0.5 text-muted opacity-60 transition-colors hover:bg-elevated hover:text-foreground group-hover:opacity-100"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                )
              })}

              <button
                type="button"
                onClick={handleAddBlankTab}
                title="新建页签"
                aria-label="新建页签"
                className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-secondary transition-colors hover:bg-elevated hover:text-foreground"
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>

            {tabs.length > 1 && (
              <button
                type="button"
                onClick={handleCloseOtherTabs}
                className="shrink-0 rounded-btn px-2 py-1 text-[10px] text-muted transition-colors hover:bg-elevated hover:text-foreground"
                title="仅保留当前页签"
              >
                关闭其他
              </button>
            )}
          </div>

          {/* 浏览器地址与导航栏 */}
          {activeTab && !activeTab.isNewTab && (
            <BrowserToolbar
              tab={activeTab}
              onHistoryStep={handleHistoryStep}
              onReload={handleReloadTab}
              onNavigate={navigateTab}
              onToggleMode={handleToggleTabMode}
              onBookmark={openBookmarkDialog}
              onDuplicate={handleDuplicateTab}
            />
          )}

          {/* LRU 保活多页签内容视口 */}
          <div className="relative min-h-0 flex-1 overflow-hidden">
            {tabs.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center p-6 text-center">
                <Globe className="mb-3 h-10 w-10 text-muted/40" />
                <div className="text-sm font-medium text-foreground">暂无打开的页签</div>
                <p className="mt-1 max-w-sm text-xs text-muted">
                  点击左侧网站缩略图卡片即可在右侧打开，也可以新建页签直接输入网址。
                </p>
                <div className="mt-4 flex gap-2">
                  <button
                    type="button"
                    onClick={handleAddBlankTab}
                    className="inline-flex h-8 items-center gap-1 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:opacity-90"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    新建页签
                  </button>
                  <button
                    type="button"
                    onClick={openCreateDialog}
                    className="inline-flex h-8 items-center gap-1 rounded-btn border border-border bg-elevated px-3 text-xs text-secondary hover:text-foreground"
                  >
                    添加外部网站
                  </button>
                </div>
              </div>
            ) : (
              tabs.map(tab => (
                <BrowserTabPane
                  key={tab.id}
                  tab={tab}
                  active={activeTab?.id === tab.id}
                  mounted={mountedTabIds.has(tab.id)}
                  proxyToken={proxyToken}
                  items={items}
                  registerIframe={registerIframe}
                  onNewTabOpenUrl={handleNewTabOpenUrl}
                  onNewTabOpenSite={handleNewTabOpenSite}
                />
              ))
            )}
          </div>

          {activeTab && !activeTab.isNewTab && (
            <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border/60 bg-surface/60 px-3 py-1 text-[10px] text-muted">
              <span className="truncate">
                {activeTab.embedMode === 'proxy'
                  ? '页签接管模式：站内点击跳转链接将自动在右侧新页签打开，并隔离于独立沙箱'
                  : '直连模式：保留目标站登录态与完整 SPA；若遇站内跳出新窗口或白屏禁嵌，可点上方「直连」切换为接管模式'}
              </span>
              <span className="shrink-0 font-mono text-muted/70">{getHost(activeTab.url)}</span>
            </div>
          )}
        </section>
      </div>

      <SiteFormDialog
        open={dialogOpen}
        mode={dialogMode}
        initialItem={editingItem}
        defaultUrl={dialogDefaults.url ?? ''}
        defaultTitle={dialogDefaults.title ?? ''}
        defaultEmbedMode={dialogDefaults.embedMode ?? 'direct'}
        categories={presetCategories}
        saving={createMutation.isPending || updateMutation.isPending}
        onClose={() => setDialogOpen(false)}
        onSubmit={handleDialogSubmit}
      />
    </div>
  )
}
