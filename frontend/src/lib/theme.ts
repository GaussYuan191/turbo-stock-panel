// 主题管理 — 暗色(默认) / 亮色切换
//
// 机制:
//   - localStorage('tf-theme') 即时缓存 + 后端偏好副本，默认 dark
//   - 生效方式: html.dark class (index.css 的 CSS variables + Tailwind darkMode:class)
//   - index.html 里有预渲染内联脚本, 首屏前就设好 class, 避免闪烁 (FOUC)
//   - UI token (bg-surface/text-foreground 等) 自动跟随;
//     图表画布不吃 CSS 变量, 统一走 useChartTheme() 取调色板
import { useEffect, useState } from 'react'
import { hydrateUiPrefs, setUiPref } from '@/lib/uiPrefs'

const KEY = 'tf-theme'
const EVENT = 'tf-theme-change'

export type Theme = 'dark' | 'light'

export function getTheme(): Theme {
  try {
    return localStorage.getItem(KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

/** 恢复后端偏好时只应用主题，不把默认值重新写回后端。 */
export function applyTheme(theme: Theme) {
  document.documentElement.classList.toggle('dark', theme === 'dark')
  window.dispatchEvent(new CustomEvent(EVENT, { detail: theme }))
}

export function setTheme(theme: Theme) {
  setUiPref(KEY, theme)
  applyTheme(theme)
}

export function toggleTheme(): Theme {
  const next: Theme = getTheme() === 'dark' ? 'light' : 'dark'
  setTheme(next)
  return next
}

/** 订阅当前主题 (本页切换 + 其他标签页切换均同步)。 */
export function useTheme(): Theme {
  const [theme, set] = useState<Theme>(getTheme)
  useEffect(() => {
    let active = true
    const onChange = () => {
      if (!active) return
      const value = getTheme()
      document.documentElement.classList.toggle('dark', value === 'dark')
      set(value)
    }
    window.addEventListener(EVENT, onChange)
    window.addEventListener('storage', onChange)  // 跨标签页同步
    // 登录页在同一 SPA 内跳转，首次回填若为 401，挂载后仍须重新恢复主题。
    void hydrateUiPrefs().then(onChange)
    return () => {
      active = false
      window.removeEventListener(EVENT, onChange)
      window.removeEventListener('storage', onChange)
    }
  }, [])
  return theme
}

// ================================================================
// 图表调色板 — ECharts / lightweight-charts 画布不吃 CSS 变量,
// 所有图表组件统一从这里取色, 主题切换时依赖 useTheme 重建 option。
// bull/bear/accent 等语义色双主题一致, 不在此重复定义。
// ================================================================

export interface ChartTheme {
  /** 轴刻度/图例等常规文字 */
  text: string
  /** 信息条/图例里的强调文字 */
  textStrong: string
  /** 网格线 */
  grid: string
  /** 轴线/边框 */
  border: string
  /** 十字光标线 */
  crosshair: string
  /** 十字光标轴标签背景 */
  crosshairLabelBg: string
  /** tooltip 背景 */
  tooltipBg: string
  /** tooltip 边框 */
  tooltipBorder: string
  /** tooltip 文字 */
  tooltipText: string
  /** 半透明信息条背景 (K线图左上角 OHLC 条) */
  infoBarBg: string
  /** dataZoom 滑块填充 */
  zoomFill: string
  /** 分时图均价线以外的弱填充 */
  fillSubtle: string
  /** 卡片表面色 (供 treemap 分隔线等使用) */
  surface: string
  /** 语义色 (亮/暗双模式自适应) */
  accent: string
  bull: string
  bear: string
  warning: string
}

const DARK: ChartTheme = {
  text: '#A1A1AA',
  textStrong: '#E4E4E7',
  grid: 'rgba(255,255,255,0.06)',
  border: '#27272A',
  crosshair: 'rgba(255,255,255,0.25)',
  crosshairLabelBg: '#333',
  tooltipBg: 'rgba(24,24,27,0.95)',
  tooltipBorder: 'rgba(255,255,255,0.1)',
  tooltipText: '#E4E4E7',
  infoBarBg: 'rgba(39,39,42,0.6)',
  zoomFill: 'rgba(255,255,255,0.06)',
  fillSubtle: 'rgba(255,255,255,0.04)',
  surface: '#17171A',
  accent: '#3B82F6',
  bull: '#F04438',
  bear: '#12B76A',
  warning: '#FA940A',
}

const LIGHT: ChartTheme = {
  text: '#585F6B',
  textStrong: '#191C24',
  grid: 'rgba(15,23,42,0.06)',
  border: '#D9DEE6',
  crosshair: 'rgba(15,23,42,0.28)',
  crosshairLabelBg: '#475569',
  tooltipBg: 'rgba(255,255,255,0.98)',
  tooltipBorder: '#D9DEE6',
  tooltipText: '#191C24',
  infoBarBg: 'rgba(245,246,248,0.92)',
  zoomFill: 'rgba(15,23,42,0.06)',
  fillSubtle: 'rgba(15,23,42,0.04)',
  surface: '#FFFFFF',
  accent: '#2563EB',
  bull: '#EF3B2D',
  bear: '#109E5B',
  warning: '#CF7705',
}

export function chartTheme(theme: Theme): ChartTheme {
  return theme === 'dark' ? DARK : LIGHT
}

/** hook: 当前主题的图表调色板 (主题切换自动触发重渲染)。 */
export function useChartTheme(): ChartTheme {
  return chartTheme(useTheme())
}
