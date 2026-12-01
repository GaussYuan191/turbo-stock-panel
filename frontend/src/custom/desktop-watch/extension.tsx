import { Bird, CircleDot, Monitor } from 'lucide-react'
import { toast } from '@/components/Toast'
import type { FrontendExtension, FrontendSlotContextMap } from '@/extensions/types'
import { useDesktopBridge, type DesktopWatchMode } from '@/lib/desktopWatchBridge'

function OpenDesktopWatch({ selectedGroup }: FrontendSlotContextMap['watchlist.toolbar']) {
  const open = useDesktopBridge()?.desktop_open_watch
  if (!open) return null
  async function show(mode: DesktopWatchMode) {
    try {
      if (await open?.(selectedGroup === 'all' ? null : selectedGroup, mode)) return
    } catch { /* Report a single failure to the workbench. */ }
    toast('无法打开桌面盯盘，请重试', 'error')
  }
  const button = 'inline-flex h-8 shrink-0 items-center gap-1.5 px-2.5 text-xs text-muted hover:bg-hover hover:text-foreground'
  return (
    <div className="inline-flex shrink-0 rounded-btn border border-border">
      <button type="button" title="打开置顶行情横幅" className={button} onClick={() => void show('ticker')}>
        <Monitor className="h-3.5 w-3.5" aria-hidden="true" /> 桌面盯盘
      </button>
      <button type="button" aria-label="打开盯盘悬浮球" title="打开盯盘悬浮球" className={`${button} border-l border-border`} onClick={() => void show('ball')}>
        <CircleDot className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
      <button type="button" aria-label="打开盯盘桌宠" title="打开盯盘桌宠" className={`${button} border-l border-border`} onClick={() => void show('pet')}>
        <Bird className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </div>
  )
}

const extension: FrontendExtension = {
  id: 'tsp.desktop.watch',
  apiVersion: 1,
  slots: [{ name: 'watchlist.toolbar', id: 'desktop-watch', component: OpenDesktopWatch }],
}

export default extension
