/**
 * 外部系统站点新增 / 编辑弹窗（外部系统页面与设置页共用）。
 *
 * - 每次打开或切换编辑对象时重置全部表单状态，避免编辑态泄漏到新增态；
 * - 支持「自动识别」通过后端 SSRF 防护探针读取标题、简介、favicon 与 iframe 嵌入限制。
 */
import { useEffect, useState } from 'react'
import { Globe, Loader2, ShieldAlert, Sparkles, X } from 'lucide-react'
import { api, type ExternalSystemEmbedMode, type ExternalSystemItem, type ExternalSystemSource } from '@/lib/api'
import { sanitizeExtUrl } from '@/components/dashboard/layout'
import { cn } from '@/lib/cn'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { toast } from '@/components/Toast'

export const DEFAULT_EXTERNAL_CATEGORIES = ['盘面看板', '策略投研', '行情数据', '资讯舆情', '工具箱', '其他'] as const

export interface SiteFormValues {
  title: string
  url: string
  source: ExternalSystemSource
  category: string
  description: string
  embed_mode: ExternalSystemEmbedMode
  icon_url: string
  enabled: boolean
}

export interface SiteFormDialogProps {
  open: boolean
  mode: 'create' | 'edit'
  initialItem?: ExternalSystemItem | null
  defaultUrl?: string
  defaultTitle?: string
  defaultEmbedMode?: ExternalSystemEmbedMode
  categories?: readonly string[]
  saving?: boolean
  onClose: () => void
  onSubmit: (values: SiteFormValues) => Promise<void> | void
}

function normalizeInputUrl(raw: string): string {
  const s = raw.trim()
  if (!s) return ''
  if (/^https?:\/\//i.test(s)) return s
  if (/^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/.test(s)) return `https://${s}`
  return s
}

export function SiteFormDialog({
  open,
  mode,
  initialItem,
  defaultUrl = '',
  defaultTitle = '',
  defaultEmbedMode = 'direct',
  categories = DEFAULT_EXTERNAL_CATEGORIES,
  saving = false,
  onClose,
  onSubmit,
}: SiteFormDialogProps) {
  const backdrop = useDialogBackdrop(() => {
    if (!saving) onClose()
  })

  const [title, setTitle] = useState('')
  const [url, setUrl] = useState('')
  const [source, setSource] = useState<ExternalSystemSource>('custom')
  const [category, setCategory] = useState<string>('盘面看板')
  const [description, setDescription] = useState('')
  const [embedMode, setEmbedMode] = useState<ExternalSystemEmbedMode>(defaultEmbedMode)
  const [iconUrl, setIconUrl] = useState('')
  const [enabled, setEnabled] = useState(true)
  const [urlError, setUrlError] = useState('')
  const [probing, setProbing] = useState(false)
  const [probeHint, setProbeHint] = useState<{ blocked: boolean; text: string } | null>(null)

  useEffect(() => {
    if (!open) return
    if (mode === 'edit' && initialItem) {
      setTitle(initialItem.title)
      setUrl(initialItem.url)
      setSource(initialItem.source)
      setCategory(initialItem.category || '其他')
      setDescription(initialItem.description || '')
      setEmbedMode(initialItem.embed_mode || 'direct')
      setIconUrl(initialItem.icon_url || '')
      setEnabled(initialItem.enabled !== false)
    } else {
      setTitle(defaultTitle)
      setUrl(defaultUrl)
      setSource('custom')
      setCategory('其他')
      setDescription('')
      setEmbedMode(defaultEmbedMode)
      setIconUrl('')
      setEnabled(true)
    }
    setUrlError('')
    setProbeHint(null)
    setProbing(false)
  }, [open, mode, initialItem, defaultUrl, defaultTitle, defaultEmbedMode])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !saving) onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, saving, onClose])

  if (!open) return null

  const categoryOptions = [...new Set([...DEFAULT_EXTERNAL_CATEGORIES, ...categories])].slice(0, 12)

  const handleProbe = async () => {
    const candidate = normalizeInputUrl(url)
    const clean = sanitizeExtUrl(candidate)
    if (!clean) {
      setUrlError('请输入合法的 http/https 外部网址（不能是本站地址）')
      return
    }
    setUrl(clean)
    setUrlError('')
    setProbing(true)
    setProbeHint(null)
    try {
      const meta = await api.externalSystemsProbeMeta(clean)
      if (!title.trim() && meta.title) setTitle(meta.title.slice(0, 40))
      if (!description.trim() && meta.description) setDescription(meta.description.slice(0, 200))
      if (!iconUrl.trim() && meta.icon_url) setIconUrl(meta.icon_url)
      if (meta.iframe_blocked) {
        setEmbedMode('proxy')
        setProbeHint({
          blocked: true,
          text: '检测到该网站限制直接 iframe 嵌入，已自动推荐「页签接管模式」',
        })
      } else {
        setProbeHint({
          blocked: false,
          text: '已识别网站信息，当前支持直连嵌入；如需拦截站内新窗口跳转可切换为「页签接管模式」',
        })
      }
    } catch (e) {
      toast(e instanceof Error ? e.message : '自动识别失败，可手动填写', 'error')
    } finally {
      setProbing(false)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const candidate = normalizeInputUrl(url)
    const clean = sanitizeExtUrl(candidate)
    if (!clean) {
      setUrlError('仅支持 http(s) 外部网址，且不能指向本站地址')
      return
    }
    const cleanIcon = iconUrl.trim() ? sanitizeExtUrl(iconUrl.trim()) : ''
    if (iconUrl.trim() && !cleanIcon) {
      setUrlError('图标地址仅支持 http(s) 外部链接')
      return
    }
    setUrlError('')
    const fallbackTitle = new URL(clean).hostname
    await onSubmit({
      title: title.trim().slice(0, 40) || fallbackTitle,
      url: clean,
      source,
      category: category.trim().slice(0, 20) || '其他',
      description: description.trim().slice(0, 200),
      embed_mode: embedMode,
      icon_url: cleanIcon || '',
      enabled,
    })
  }

  return (
    <div
      {...backdrop}
      className="fixed inset-0 z-[120] flex items-center justify-center bg-black/55 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ext-site-dialog-title"
    >
      <form
        onSubmit={handleSubmit}
        onClick={e => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-border px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Globe className="h-4 w-4 text-accent" />
            <h2 id="ext-site-dialog-title" className="text-sm font-semibold text-foreground">
              {mode === 'edit' ? (source === 'builtin' ? '编辑内置网站' : '编辑外部网站') : '添加外部网站'}
            </h2>
            {mode === 'edit' && (
              <span
                className={cn(
                  'rounded-full border px-1.5 py-0.5 text-[10px] font-medium',
                  source === 'builtin'
                    ? 'border-accent/35 bg-accent/10 text-accent'
                    : 'border-border bg-elevated text-secondary',
                )}
              >
                {source === 'builtin' ? '内置' : '自定义'}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            aria-label="关闭弹窗"
            className="rounded-btn p-1 text-muted transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {/* 网址 + 自动识别 */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-foreground">
              网站地址 <span className="text-danger">*</span>
            </label>
            <div className="flex gap-2">
              <input
                value={url}
                onChange={e => {
                  setUrl(e.target.value)
                  setUrlError('')
                  setProbeHint(null)
                }}
                placeholder="https://example.com/..."
                autoFocus
                className="min-w-0 flex-1 rounded-input border border-border bg-base px-3 py-2 font-mono text-xs text-foreground placeholder:text-muted/50 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
              />
              <button
                type="button"
                onClick={handleProbe}
                disabled={probing || !url.trim()}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-input border border-border bg-elevated px-3 py-2 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground disabled:opacity-50"
              >
                {probing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5 text-accent" />}
                自动识别
              </button>
            </div>
            {urlError && <div className="mt-1 text-[11px] text-danger">{urlError}</div>}
            {probeHint && (
              <div
                className={cn(
                  'mt-1.5 flex items-start gap-1.5 rounded-md border px-2.5 py-1.5 text-[11px]',
                  probeHint.blocked
                    ? 'border-warning/30 bg-warning/10 text-warning'
                    : 'border-accent/25 bg-accent/10 text-accent',
                )}
              >
                {probeHint.blocked && <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />}
                <span>{probeHint.text}</span>
              </div>
            )}
          </div>

          {/* 名称 */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-foreground">显示名称</label>
            <input
              value={title}
              onChange={e => setTitle(e.target.value)}
              maxLength={40}
              placeholder="留空则使用域名"
              className="w-full rounded-input border border-border bg-base px-3 py-2 text-xs text-foreground placeholder:text-muted/50 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </div>

          {/* 分类 */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-foreground">网站分类</label>
            <div className="mb-2 flex flex-wrap gap-1.5">
              {categoryOptions.map(cat => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCategory(cat)}
                  className={cn(
                    'rounded-full border px-2.5 py-0.5 text-[11px] transition-colors',
                    category === cat
                      ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                      : 'border-border bg-base text-secondary hover:text-foreground',
                  )}
                >
                  {cat}
                </button>
              ))}
            </div>
            <input
              value={category}
              onChange={e => setCategory(e.target.value)}
              maxLength={20}
              placeholder="或输入自定义分类名（≤20字）"
              className="w-full rounded-input border border-border bg-base px-3 py-1.5 text-xs text-foreground placeholder:text-muted/50 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </div>

          {/* 加载模式 */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-foreground">加载模式</label>
            <div className="grid grid-cols-2 gap-2">
              {(
                [
                  {
                    value: 'direct',
                    label: '直连模式',
                    desc: '浏览器直接加载，保留目标站登录态与完整 SPA 体验',
                  },
                  {
                    value: 'proxy',
                    label: '页签接管模式',
                    desc: '通过后端沙箱代理加载，自动拦截站内跳出链接并在右侧新页签打开',
                  },
                ] as const
              ).map(opt => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setEmbedMode(opt.value)}
                  className={cn(
                    'rounded-lg border px-3 py-2 text-left transition-colors',
                    embedMode === opt.value
                      ? 'border-accent/50 bg-accent/10 text-accent'
                      : 'border-border bg-base text-secondary hover:bg-elevated/60 hover:text-foreground',
                  )}
                >
                  <div className="text-xs font-medium">{opt.label}</div>
                  <div className="mt-0.5 text-[10px] leading-4 opacity-80">{opt.desc}</div>
                </button>
              ))}
            </div>
          </div>

          {/* 简介 + 图标 */}
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-foreground">简介（可选）</label>
              <input
                value={description}
                onChange={e => setDescription(e.target.value)}
                maxLength={200}
                placeholder="用途说明或备注"
                className="w-full rounded-input border border-border bg-base px-3 py-1.5 text-xs text-foreground placeholder:text-muted/50 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-foreground">图标 URL（可选）</label>
              <input
                value={iconUrl}
                onChange={e => setIconUrl(e.target.value)}
                placeholder="https://.../favicon.ico"
                className="w-full rounded-input border border-border bg-base px-3 py-1.5 font-mono text-xs text-foreground placeholder:text-muted/50 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
              />
            </div>
          </div>

          {mode === 'edit' && (
            <label className="flex cursor-pointer items-center justify-between rounded-lg border border-border/70 bg-base/60 px-3 py-2">
              <div>
                <div className="text-xs font-medium text-foreground">启用该站点</div>
                <div className="text-[10px] text-muted">停用后在「外部系统」左侧列表隐藏，仍保留在设置中</div>
              </div>
              <input
                type="checkbox"
                checked={enabled}
                onChange={e => setEnabled(e.target.checked)}
                className="h-4 w-4 accent-accent"
              />
            </label>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-border bg-base/40 px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="h-8 rounded-btn border border-border px-3 text-xs text-secondary transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={saving}
            className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3.5 text-xs font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {mode === 'edit' ? '保存修改' : '确认添加'}
          </button>
        </div>
      </form>
    </div>
  )
}
