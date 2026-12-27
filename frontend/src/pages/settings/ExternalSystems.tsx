/**
 * 设置 → 外部系统配置面板。
 *
 * 管理「内置」与「用户自定义」两类外部网站链接：
 * - 内置链接支持自由新增、编辑、排序、启停与永久删除（默认内置删除后重启不会自动恢复）；
 * - 提供「恢复默认内置」按钮，仅补回缺失的出厂默认站点，不影响已有修改与自定义站点。
 */
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowDown,
  ArrowUp,
  ExternalLink,
  Globe,
  Pencil,
  Plus,
  RotateCcw,
  Shield,
  Trash2,
} from 'lucide-react'
import { api, type ExternalSystemItem } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { toast } from '@/components/Toast'
import { SiteFormDialog, type SiteFormValues } from '@/components/external-systems/SiteFormDialog'

type FilterKey = 'builtin' | 'custom' | 'all'

function getHost(url: string): string {
  try {
    return new URL(url).hostname
  } catch {
    return ''
  }
}

export function SettingsExternalSystemsPanel() {
  const qc = useQueryClient()
  const { data, isLoading } = useQuery({
    queryKey: QK.externalSystems,
    queryFn: () => api.externalSystemsList({ includeDisabled: true }),
    staleTime: 30_000,
  })

  const items = useMemo(() => data?.items ?? [], [data?.items])
  const categories = data?.categories ?? []

  const [filter, setFilter] = useState<FilterKey>('builtin')
  const [dialogOpen, setDialogOpen] = useState(false)
  const [dialogMode, setDialogMode] = useState<'create' | 'edit'>('create')
  const [editingItem, setEditingItem] = useState<ExternalSystemItem | null>(null)
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)

  const filtered = useMemo(() => {
    if (filter === 'all') return items
    return items.filter(it => it.source === filter)
  }, [items, filter])

  const counts = useMemo(() => {
    let builtin = 0
    let custom = 0
    for (const it of items) {
      if (it.source === 'builtin') builtin += 1
      else custom += 1
    }
    return { builtin, custom, all: items.length }
  }, [items])

  const invalidate = () => qc.invalidateQueries({ queryKey: QK.externalSystems })

  const createMutation = useMutation({
    mutationFn: (values: SiteFormValues) => api.externalSystemsCreate(values),
    onSuccess: () => {
      toast('已添加外部网站', 'success')
      setDialogOpen(false)
      invalidate()
    },
    onError: (e: Error) => toast(e.message || '添加失败', 'error'),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Partial<SiteFormValues> }) =>
      api.externalSystemsUpdate(id, patch),
    onSuccess: () => {
      setDialogOpen(false)
      setEditingItem(null)
      invalidate()
    },
    onError: (e: Error) => toast(e.message || '保存失败', 'error'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => api.externalSystemsDelete(id),
    onSuccess: () => {
      toast('已删除网站链接', 'success')
      setConfirmDeleteId(null)
      invalidate()
    },
    onError: (e: Error) => toast(e.message || '删除失败', 'error'),
  })

  const reorderMutation = useMutation({
    mutationFn: (ids: string[]) => api.externalSystemsReorder(ids),
    onSuccess: () => invalidate(),
    onError: (e: Error) => toast(e.message || '排序保存失败', 'error'),
  })

  const resetMutation = useMutation({
    mutationFn: () => api.externalSystemsResetBuiltins(),
    onSuccess: () => {
      toast('已补回缺失的默认内置链接', 'success')
      invalidate()
    },
    onError: (e: Error) => toast(e.message || '恢复失败', 'error'),
  })

  const openCreateCustom = () => {
    setDialogMode('create')
    setEditingItem(null)
    setDialogOpen(true)
  }

  const openEdit = (item: ExternalSystemItem) => {
    setDialogMode('edit')
    setEditingItem(item)
    setDialogOpen(true)
  }

  const handleMove = (itemId: string, dir: -1 | 1) => {
    const idx = filtered.findIndex(x => x.id === itemId)
    const swapIdx = idx + dir
    if (idx < 0 || swapIdx < 0 || swapIdx >= filtered.length) return
    const nextIds = items.map(x => x.id)
    const posA = nextIds.indexOf(filtered[idx].id)
    const posB = nextIds.indexOf(filtered[swapIdx].id)
    if (posA < 0 || posB < 0) return
    ;[nextIds[posA], nextIds[posB]] = [nextIds[posB], nextIds[posA]]
    reorderMutation.mutate(nextIds)
  }

  const handleSubmit = async (values: SiteFormValues) => {
    if (dialogMode === 'edit' && editingItem) {
      await updateMutation.mutateAsync({ id: editingItem.id, patch: values })
      toast('已更新网站配置', 'success')
    } else {
      await createMutation.mutateAsync(values)
    }
  }

  return (
    <div className="max-w-5xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">外部系统配置</h2>
          <p className="mt-0.5 text-xs text-muted">
            内置链接由仓库清单（<code className="font-mono text-[11px]">external_systems_builtins.json</code>）统一维护，可在此编辑、排序、启停、永久删除或一键补回；界面仅支持新增用户自定义链接。
          </p>
        </div>
        <Link
          to="/external-systems"
          className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-btn border border-border bg-elevated px-3 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground"
        >
          <ExternalLink className="h-3.5 w-3.5" />
          打开外部系统页
        </Link>
      </div>

      <section className="rounded-card border border-border bg-surface p-5">
        {/* 筛选与操作栏 */}
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex rounded-lg border border-border bg-base p-0.5">
            {(
              [
                { key: 'builtin', label: `内置链接 (${counts.builtin})` },
                { key: 'custom', label: `用户自定义 (${counts.custom})` },
                { key: 'all', label: `全部 (${counts.all})` },
              ] as const
            ).map(tab => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setFilter(tab.key)}
                className={cn(
                  'rounded-md px-3 py-1 text-xs transition-colors',
                  filter === tab.key
                    ? 'bg-accent/15 font-medium text-accent'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={openCreateCustom}
              className="inline-flex h-8 items-center gap-1 rounded-btn bg-accent px-3 text-xs font-medium text-white transition-opacity hover:opacity-90"
            >
              <Plus className="h-3.5 w-3.5" />
              新增自定义链接
            </button>
            <button
              type="button"
              onClick={() => resetMutation.mutate()}
              disabled={resetMutation.isPending}
              title="补回被删除的默认内置链接（鳄鱼罗盘、韭圈投研、投资实验室），不影响其他修改"
              className="inline-flex h-8 items-center gap-1 rounded-btn border border-border bg-base px-2.5 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              恢复默认内置
            </button>
          </div>
        </div>

        {/* 列表 */}
        {isLoading ? (
          <div className="py-10 text-center text-xs text-muted">加载中…</div>
        ) : filtered.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border py-10 text-center">
            <Globe className="mx-auto mb-2 h-6 w-6 text-muted/50" />
            <div className="text-xs text-muted">
              {filter === 'builtin'
                ? '当前无内置链接，如需补回可点击「恢复默认内置」'
                : '当前分类下暂无外部网站链接'}
            </div>
            {filter === 'builtin' ? (
              <button
                type="button"
                onClick={() => resetMutation.mutate()}
                disabled={resetMutation.isPending}
                className="mt-3 inline-flex items-center gap-1 rounded-btn bg-accent/15 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/25 disabled:opacity-50"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                恢复默认内置
              </button>
            ) : (
              <button
                type="button"
                onClick={openCreateCustom}
                className="mt-3 inline-flex items-center gap-1 rounded-btn bg-accent/15 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/25"
              >
                <Plus className="h-3.5 w-3.5" />
                新增自定义链接
              </button>
            )}
          </div>
        ) : (
          <div className="divide-y divide-border/60 rounded-lg border border-border/70 bg-base/40">
            {filtered.map((item, idx) => {
              const host = getHost(item.url)
              const isConfirming = confirmDeleteId === item.id
              return (
                <div
                  key={item.id}
                  className={cn(
                    'flex flex-wrap items-center gap-3 px-3.5 py-3 transition-colors hover:bg-elevated/35',
                    !item.enabled && 'opacity-60',
                  )}
                >
                  {/* 图标 */}
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-border bg-surface text-xs font-semibold text-accent">
                    {item.icon_url ? (
                      <img
                        src={item.icon_url}
                        alt=""
                        className="h-5 w-5 object-contain"
                        onError={e => { (e.currentTarget as HTMLImageElement).style.display = 'none' }}
                      />
                    ) : (
                      (item.title || host || 'W').slice(0, 1).toUpperCase()
                    )}
                  </div>

                  {/* 信息 */}
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-sm font-medium text-foreground">{item.title}</span>
                      <span
                        className={cn(
                          'rounded-full border px-1.5 py-0.5 text-[10px] font-medium',
                          item.source === 'builtin'
                            ? 'border-accent/35 bg-accent/10 text-accent'
                            : 'border-border bg-elevated text-secondary',
                        )}
                      >
                        {item.source === 'builtin' ? '内置' : '自定义'}
                      </span>
                      <span className="rounded-full border border-border/80 bg-surface px-1.5 py-0.5 text-[10px] text-muted">
                        {item.category}
                      </span>
                      {item.embed_mode === 'proxy' && (
                        <span className="inline-flex items-center gap-0.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-600 dark:text-emerald-400">
                          <Shield className="h-2.5 w-2.5" />
                          页签接管
                        </span>
                      )}
                      {!item.enabled && (
                        <span className="rounded-full border border-warning/30 bg-warning/10 px-1.5 py-0.5 text-[10px] text-warning">
                          已停用
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[11px] text-muted" title={item.url}>
                      {item.url}
                    </div>
                    {item.description && (
                      <div className="mt-0.5 truncate text-[11px] text-secondary">{item.description}</div>
                    )}
                  </div>

                  {/* 操作 */}
                  <div className="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      onClick={() => handleMove(item.id, -1)}
                      disabled={idx === 0 || reorderMutation.isPending}
                      title="上移"
                      aria-label={`上移 ${item.title}`}
                      className="rounded-btn p-1.5 text-muted transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-30"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleMove(item.id, 1)}
                      disabled={idx === filtered.length - 1 || reorderMutation.isPending}
                      title="下移"
                      aria-label={`下移 ${item.title}`}
                      className="rounded-btn p-1.5 text-muted transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-30"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={item.enabled}
                      aria-label={`启用 ${item.title}`}
                      title={item.enabled ? '点击停用' : '点击启用'}
                      onClick={() =>
                        updateMutation.mutate({
                          id: item.id,
                          patch: { enabled: !item.enabled },
                        })
                      }
                      className={cn(
                        'mx-1 relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors',
                        item.enabled ? 'border-accent/50 bg-accent' : 'border-border bg-elevated',
                      )}
                    >
                      <span
                        className={cn(
                          'inline-block h-3.5 w-3.5 rounded-full bg-white shadow-sm transition-transform',
                          item.enabled ? 'translate-x-[18px]' : 'translate-x-0.5',
                        )}
                      />
                    </button>
                    <button
                      type="button"
                      onClick={() => openEdit(item)}
                      title="编辑"
                      aria-label={`编辑 ${item.title}`}
                      className="rounded-btn p-1.5 text-secondary transition-colors hover:bg-elevated hover:text-foreground"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    {isConfirming ? (
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => deleteMutation.mutate(item.id)}
                          disabled={deleteMutation.isPending}
                          className="rounded-btn bg-danger px-2 py-1 text-[11px] font-medium text-white hover:opacity-90 disabled:opacity-50"
                        >
                          确认删除
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="rounded-btn border border-border px-2 py-1 text-[11px] text-secondary hover:bg-elevated"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(item.id)}
                        title="删除"
                        aria-label={`删除 ${item.title}`}
                        className="rounded-btn p-1.5 text-muted transition-colors hover:bg-danger/10 hover:text-danger"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <SiteFormDialog
        open={dialogOpen}
        mode={dialogMode}
        initialItem={editingItem}
        categories={categories}
        saving={createMutation.isPending || updateMutation.isPending}
        onClose={() => setDialogOpen(false)}
        onSubmit={handleSubmit}
      />
    </div>
  )
}
