/**
 * 外部系统左侧网站缩略图卡片。
 *
 * 性能优化:
 * - 使用 `React.memo` + CSS `contain: layout style paint` 隔离重排重绘；
 * - 默认渲染轻量微型浏览器预览卡；仅当用户主动开启「实时缩略图」且满足
 *   `inView`（IntersectionObserver）、非右侧当前激活站点（`!skipLivePreview`，避免双倍加载重页面）
 *   以及并发上限 `MAX_LIVE_THUMBS = 3` 时，才错峰挂载缩放后的 iframe 预览。
 */
import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { ExternalLink, Layers, Pencil, Plus, Shield, Trash2 } from 'lucide-react'
import type { ExternalSystemItem } from '@/lib/api'
import { cn } from '@/lib/cn'

const VIRTUAL_W = 1280
const VIRTUAL_H = 720
const MAX_LIVE_THUMBS = 3
const STAGGER_MS = 180

const CATEGORY_GRADIENTS: Record<string, string> = {
  '盘面看板': 'from-sky-500/20 via-indigo-500/10 to-slate-900/40',
  '策略投研': 'from-emerald-500/20 via-teal-500/10 to-slate-900/40',
  '行情数据': 'from-amber-500/20 via-orange-500/10 to-slate-900/40',
  '资讯舆情': 'from-rose-500/20 via-pink-500/10 to-slate-900/40',
  '工具箱': 'from-violet-500/20 via-purple-500/10 to-slate-900/40',
}

function getHost(url: string): string {
  try {
    return new URL(url).hostname
  } catch {
    return url
  }
}

export interface SiteThumbnailCardProps {
  item: ExternalSystemItem
  index: number
  isActive: boolean
  openTabCount: number
  liveThumbEnabled: boolean
  skipLivePreview?: boolean
  proxyToken: string
  onOpen: (item: ExternalSystemItem) => void
  onOpenNewTab: (item: ExternalSystemItem) => void
  onEdit: (item: ExternalSystemItem) => void
  onDelete: (item: ExternalSystemItem) => void
}

export const SiteThumbnailCard = memo(function SiteThumbnailCard({
  item,
  index,
  isActive,
  openTabCount,
  liveThumbEnabled,
  skipLivePreview = false,
  proxyToken,
  onOpen,
  onOpenNewTab,
  onEdit,
  onDelete,
}: SiteThumbnailCardProps) {
  const previewRef = useRef<HTMLDivElement>(null)
  const [inView, setInView] = useState(() =>
    typeof IntersectionObserver === 'undefined' ? index < 2 : false,
  )
  const [mountReady, setMountReady] = useState(false)
  const [scale, setScale] = useState(0.2)
  const [loaded, setLoaded] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)

  const host = useMemo(() => getHost(item.url), [item.url])
  const faviconSrc = useMemo(() => {
    if (item.icon_url) return item.icon_url
    try {
      return `${new URL(item.url).origin}/favicon.ico`
    } catch {
      return ''
    }
  }, [item.icon_url, item.url])
  const [iconFailed, setIconFailed] = useState(false)
  useEffect(() => setIconFailed(false), [faviconSrc])

  const gradient = CATEGORY_GRADIENTS[item.category] ?? 'from-accent/20 via-slate-500/10 to-slate-900/40'

  useEffect(() => {
    const el = previewRef.current
    if (!el || inView || typeof IntersectionObserver === 'undefined') return
    const obs = new IntersectionObserver(
      entries => {
        if (entries.some(e => e.isIntersecting)) {
          setInView(true)
          obs.disconnect()
        }
      },
      { rootMargin: '80px' },
    )
    obs.observe(el)
    return () => obs.disconnect()
  }, [inView])

  const eligibleForLive =
    liveThumbEnabled &&
    !skipLivePreview &&
    inView &&
    index < MAX_LIVE_THUMBS &&
    (item.embed_mode === 'direct' || Boolean(proxyToken))

  // 错峰挂载实时缩略图，避免抢占右侧主视口的首屏带宽与主线程
  useEffect(() => {
    if (!eligibleForLive) {
      setMountReady(false)
      return
    }
    const timer = window.setTimeout(() => setMountReady(true), STAGGER_MS * Math.min(index, MAX_LIVE_THUMBS))
    return () => window.clearTimeout(timer)
  }, [eligibleForLive, index])

  useEffect(() => {
    const el = previewRef.current
    if (!el || !eligibleForLive) return
    const update = () => {
      const w = el.clientWidth
      if (w > 0) setScale(w / VIRTUAL_W)
    }
    update()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
  }, [eligibleForLive])

  const shouldRenderLiveIframe = eligibleForLive && mountReady

  const thumbSrc = useMemo(() => {
    if (!shouldRenderLiveIframe) return ''
    if (item.embed_mode === 'proxy') {
      return `/api/external-systems/proxy?url=${encodeURIComponent(item.url)}&t=${encodeURIComponent(proxyToken)}&tab=thumb`
    }
    return item.url
  }, [shouldRenderLiveIframe, item.embed_mode, item.url, proxyToken])

  useEffect(() => {
    setLoaded(false)
  }, [thumbSrc])

  const handleCardAuxClick = (e: React.MouseEvent) => {
    if (e.button === 1) {
      e.preventDefault()
      onOpenNewTab(item)
    }
  }

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onOpen(item)}
      onAuxClick={handleCardAuxClick}
      onKeyDown={e => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onOpen(item)
        }
      }}
      className={cn(
        'group relative cursor-pointer overflow-hidden rounded-card border bg-surface transition-all duration-150 [contain:layout_style_paint]',
        isActive
          ? 'border-accent/60 ring-1 ring-accent/35 shadow-md shadow-black/15'
          : 'border-border hover:border-accent/40 hover:shadow-sm',
      )}
    >
      {/* 缩略图预览区 */}
      <div
        ref={previewRef}
        className={cn(
          'relative aspect-video w-full overflow-hidden border-b border-border/60 bg-gradient-to-br',
          gradient,
        )}
      >
        {/* 轻量微型浏览器卡片（默认展示 & 实时加载兜底） */}
        <div
          className={cn(
            'absolute inset-0 flex flex-col justify-between px-2.5 pt-2.5 pb-6 transition-opacity duration-200',
            shouldRenderLiveIframe && loaded ? 'opacity-0' : 'opacity-100',
          )}
        >
          <div className="flex items-center gap-1.5 rounded-md border border-white/10 bg-black/25 px-2 py-1 backdrop-blur-xs">
            <span className="h-1.5 w-1.5 rounded-full bg-rose-400/80" />
            <span className="h-1.5 w-1.5 rounded-full bg-amber-400/80" />
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400/80" />
            <span className="ml-1 truncate font-mono text-[9px] text-white/75">{host}</span>
            {isActive && liveThumbEnabled && (
              <span className="ml-auto shrink-0 rounded bg-accent/80 px-1 py-0.2 text-[8px] font-medium text-white">
                浏览中
              </span>
            )}
          </div>
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-white/15 bg-black/30 text-sm font-bold text-white shadow-xs">
              {faviconSrc && !iconFailed ? (
                <img
                  src={faviconSrc}
                  alt=""
                  loading="lazy"
                  className="h-5 w-5 object-contain"
                  onError={() => setIconFailed(true)}
                />
              ) : (
                (item.title || host || 'W').slice(0, 1).toUpperCase()
              )}
            </div>
            <div className="min-w-0">
              <div className="truncate text-xs font-semibold text-white drop-shadow-xs">
                {item.title}
              </div>
              <div className="truncate text-[10px] text-white/70">
                {item.description || host}
              </div>
            </div>
          </div>
        </div>

        {/* 实时缩放 iframe 缩略图（仅在用户主动开启且非当前激活站点时挂载） */}
        {shouldRenderLiveIframe && thumbSrc && (
          <iframe
            src={thumbSrc}
            title={`${item.title} 缩略图`}
            tabIndex={-1}
            loading="lazy"
            referrerPolicy="no-referrer"
            sandbox={
              item.embed_mode === 'proxy'
                ? 'allow-scripts'
                : 'allow-scripts allow-same-origin'
            }
            onLoad={() => setLoaded(true)}
            style={{
              width: `${VIRTUAL_W}px`,
              height: `${VIRTUAL_H}px`,
              transform: `scale(${scale})`,
              transformOrigin: 'top left',
            }}
            className={cn(
              'pointer-events-none select-none border-0 bg-white transition-opacity duration-300',
              loaded ? 'opacity-100' : 'opacity-0',
            )}
          />
        )}

        {/* 右上角快捷浮层 */}
        <div
          onClick={e => e.stopPropagation()}
          className={cn(
            'absolute right-1.5 top-1.5 flex items-center gap-1 rounded-md border border-white/15 bg-black/60 p-0.5 backdrop-blur-xs transition-opacity',
            confirmDelete ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 focus-within:opacity-100',
          )}
        >
          {confirmDelete ? (
            <>
              <button
                type="button"
                onClick={() => {
                  setConfirmDelete(false)
                  onDelete(item)
                }}
                className="rounded bg-danger px-1.5 py-0.5 text-[10px] font-medium text-white hover:opacity-90"
              >
                删
              </button>
              <button
                type="button"
                onClick={() => setConfirmDelete(false)}
                className="rounded px-1.5 py-0.5 text-[10px] text-white/80 hover:text-white"
              >
                取消
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => onOpenNewTab(item)}
                title="在右侧新页签打开"
                aria-label={`新页签打开 ${item.title}`}
                className="rounded p-1 text-white/85 hover:bg-white/15 hover:text-white"
              >
                <Plus className="h-3 w-3" />
              </button>
              <button
                type="button"
                onClick={() => onEdit(item)}
                title="编辑网站"
                aria-label={`编辑 ${item.title}`}
                className="rounded p-1 text-white/85 hover:bg-white/15 hover:text-white"
              >
                <Pencil className="h-3 w-3" />
              </button>
              <a
                href={item.url}
                target="_blank"
                rel="noopener noreferrer"
                title="浏览器新窗口打开"
                aria-label={`新窗口打开 ${item.title}`}
                className="rounded p-1 text-white/85 hover:bg-white/15 hover:text-white"
              >
                <ExternalLink className="h-3 w-3" />
              </a>
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                title="删除网站"
                aria-label={`删除 ${item.title}`}
                className="rounded p-1 text-rose-300 hover:bg-rose-500/30 hover:text-white"
              >
                <Trash2 className="h-3 w-3" />
              </button>
            </>
          )}
        </div>

        {/* 左上角已打开页签计数 */}
        {openTabCount > 0 && (
          <div className="pointer-events-none absolute left-1.5 top-1.5 inline-flex items-center gap-0.5 rounded-full bg-accent/90 px-1.5 py-0.5 text-[9px] font-medium text-white shadow-xs">
            <Layers className="h-2.5 w-2.5" />
            {openTabCount}
          </div>
        )}

        {/* 底部域名渐变条 */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/70 via-black/30 to-transparent px-2 pb-1 pt-4">
          <span className="truncate font-mono text-[9px] text-white/85">{host}</span>
          {item.embed_mode === 'proxy' && (
            <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-emerald-500/80 px-1 py-0.2 text-[9px] font-medium text-white">
              <Shield className="h-2.5 w-2.5" />
              接管
            </span>
          )}
        </div>
      </div>

      {/* 卡片元信息 */}
      <div className="px-2.5 py-2">
        <div className="flex items-center gap-1.5">
          <span className="min-w-0 flex-1 truncate text-xs font-medium text-foreground">
            {item.title}
          </span>
          <span
            className={cn(
              'shrink-0 rounded px-1 py-0.5 text-[9px] font-medium',
              item.source === 'builtin'
                ? 'bg-accent/15 text-accent'
                : 'bg-elevated text-secondary',
            )}
          >
            {item.source === 'builtin' ? '内置' : '自定义'}
          </span>
        </div>
        <div className="mt-1 flex items-center justify-between gap-1.5">
          <span className="truncate rounded border border-border/70 bg-base px-1.5 py-0.5 text-[9px] text-muted">
            {item.category}
          </span>
          {item.description && (
            <span className="truncate text-[10px] text-muted/80" title={item.description}>
              {item.description}
            </span>
          )}
        </div>
      </div>
    </div>
  )
})
