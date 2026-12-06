import { useState, useRef, useEffect, useMemo, type Ref } from 'react'
import { createPortal } from 'react-dom'
import { motion, AnimatePresence } from 'framer-motion'
import { Calendar, ChevronLeft, ChevronRight } from 'lucide-react'

/** 弹层固定宽度(px) — 与下方 w-[260px] 保持一致,用于水平边界裁剪计算 */
const POPUP_WIDTH = 260
/** 弹层预估高度(px) — 用于判断是否需要向上翻转 */
const POPUP_HEIGHT = 352
/** 弹层与触发按钮的间距(px) */
const POPUP_GAP = 6

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/

interface DatePickerProps {
  value: string          // YYYY-MM-DD
  onChange: (v: string) => void
  min?: string
  max?: string
  placeholder?: string
  className?: string
  buttonClassName?: string
  align?: 'left' | 'right'
  ariaLabel?: string
  ariaInvalid?: boolean
  ariaDescribedBy?: string
  name?: string
  disabled?: boolean
  required?: boolean
  clearable?: boolean
  availableDates?: readonly string[]
  editable?: boolean
  inputRef?: Ref<HTMLInputElement>
}

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']

function pad(n: number) { return String(n).padStart(2, '0') }
function toDateStr(y: number, m: number, d: number) {
  return `${y}-${pad(m + 1)}-${pad(d)}`
}
function todayStr() {
  const date = new Date()
  return toDateStr(date.getFullYear(), date.getMonth(), date.getDate())
}
function validIso(v: string | undefined): string | null {
  if (!v || !ISO_DATE_RE.test(v)) return null
  const y = Number(v.slice(0, 4))
  const m = Number(v.slice(5, 7))
  const d = Number(v.slice(8, 10))
  const dt = new Date(Date.UTC(y, m - 1, d))
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null
  return v
}
function viewDate(value: string, min?: string, max?: string) {
  const source = validIso(value) ?? validIso(max) ?? validIso(min) ?? todayStr()
  return {
    year: Number(source.slice(0, 4)),
    month: Number(source.slice(5, 7)) - 1,
  }
}

export function DatePicker({
  value,
  onChange,
  min,
  max,
  placeholder = '选择日期',
  className = '',
  buttonClassName = '',
  align = 'right',
  ariaLabel,
  ariaInvalid,
  ariaDescribedBy,
  name,
  disabled = false,
  required = false,
  clearable = false,
  availableDates,
  editable = false,
  inputRef,
}: DatePickerProps) {
  const [open, setOpen] = useState(false)
  const [showYearPicker, setShowYearPicker] = useState(false)
  // 触发容器 ref (外部点击检测 + 计算弹层坐标)
  const triggerRef = useRef<HTMLDivElement>(null)
  // 弹层 portal ref (外部点击检测)
  const popRef = useRef<HTMLDivElement>(null)
  // 弹层视口坐标 + 展开方向(open 时计算一次,避免滚动时漂移)
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)

  // 当前显示的月份
  const [viewYear, setViewYear] = useState(() => viewDate(value, min, max).year)
  const [viewMonth, setViewMonth] = useState(() => viewDate(value, min, max).month)

  const availableSet = useMemo(
    () => (availableDates && availableDates.length > 0 ? new Set(availableDates) : null),
    [availableDates],
  )

  // 当 value 外部变化时同步 view
  useEffect(() => {
    const next = viewDate(value, min, max)
    setViewYear(next.year)
    setViewMonth(next.month)
  }, [value, min, max])

  const computePos = () => {
    if (!triggerRef.current) return null
    const r = triggerRef.current.getBoundingClientRect()
    const spaceBelow = window.innerHeight - r.bottom
    // 下方空间不足 → 向上展开
    const dropUp = spaceBelow < POPUP_HEIGHT + POPUP_GAP && r.top > POPUP_HEIGHT + POPUP_GAP
    const top = dropUp
      ? Math.max(8, r.top - POPUP_HEIGHT - POPUP_GAP)
      : r.bottom + POPUP_GAP
    // 水平: 默认按 align 贴齐触发器左/右边缘, 再做右侧溢出裁剪
    const rawLeft = align === 'left' ? r.left : r.right - POPUP_WIDTH
    const left = Math.max(8, Math.min(rawLeft, window.innerWidth - POPUP_WIDTH - 8))
    return { top, left }
  }

  const openPopup = () => {
    if (disabled) return
    const nextPos = computePos()
    if (nextPos) setPos(nextPos)
    setOpen(true)
  }

  // 打开弹层: 切换开关
  const handleToggle = () => {
    if (disabled) return
    if (open) { setOpen(false); return }
    openPopup()
  }

  // 点击外部或按 Escape 关闭 (Portal 下弹层不在 ref 树内, 分别判断触发器与弹层)
  useEffect(() => {
    if (!open) return
    const handleMouseDown = (e: MouseEvent) => {
      const t = e.target as Node
      if (triggerRef.current?.contains(t)) return
      if (popRef.current?.contains(t)) return
      setOpen(false)
    }
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', handleMouseDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handleMouseDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  // 滚动 / resize 时关闭弹层 (fixed 定位不跟随滚动,关闭比重算更可靠)
  useEffect(() => {
    if (!open) return
    const close = () => setOpen(false)
    // capture: true → 捕获到任意祖先滚动容器的 scroll
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  const prevMonth = () => {
    if (viewMonth === 0) { setViewMonth(11); setViewYear(viewYear - 1) }
    else setViewMonth(viewMonth - 1)
  }
  const nextMonth = () => {
    if (viewMonth === 11) { setViewMonth(0); setViewYear(viewYear + 1) }
    else setViewMonth(viewMonth + 1)
  }

  // 构建日历格子: 周一为第一天
  const firstDay = new Date(viewYear, viewMonth, 1).getDay()
  const offset = firstDay === 0 ? 6 : firstDay - 1          // 周一=0
  const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate()
  const prevMonthDays = new Date(viewYear, viewMonth, 0).getDate()

  const minIso = validIso(min) ?? undefined
  const maxIso = validIso(max) ?? undefined
  const isOutOfRange = (ds: string) => (!!minIso && ds < minIso) || (!!maxIso && ds > maxIso)

  const cells: { day: number; cur: boolean; dateStr: string; disabled: boolean }[] = []

  // 上月尾部
  for (let i = offset - 1; i >= 0; i--) {
    const d = prevMonthDays - i
    const m = viewMonth === 0 ? 11 : viewMonth - 1
    const y = viewMonth === 0 ? viewYear - 1 : viewYear
    const ds = toDateStr(y, m, d)
    cells.push({ day: d, cur: false, dateStr: ds, disabled: isOutOfRange(ds) })
  }
  // 当月
  for (let d = 1; d <= daysInMonth; d++) {
    const ds = toDateStr(viewYear, viewMonth, d)
    cells.push({ day: d, cur: true, dateStr: ds, disabled: isOutOfRange(ds) })
  }
  // 下月头部 — 补齐到 6 行 × 7 = 42
  const remain = 42 - cells.length
  for (let d = 1; d <= remain; d++) {
    const m = viewMonth === 11 ? 0 : viewMonth + 1
    const y = viewMonth === 11 ? viewYear + 1 : viewYear
    const ds = toDateStr(y, m, d)
    cells.push({ day: d, cur: false, dateStr: ds, disabled: isOutOfRange(ds) })
  }

  const displayLabel = value || placeholder
  const today = todayStr()
  const canPickToday = !isOutOfRange(today)
  const selectedYear = validIso(value) ? Number(value.slice(0, 4)) : NaN

  return (
    <div ref={triggerRef} className={`relative inline-flex ${className}`}>
      {editable ? (
        <div
          className={`inline-flex items-center h-7 min-w-0 rounded-input border border-border
            bg-elevated focus-within:border-accent/60 transition-colors duration-150
            ${disabled ? 'opacity-50 cursor-not-allowed' : 'hover:border-accent/50'} ${buttonClassName}`}
        >
          <input
            ref={inputRef}
            type="text"
            inputMode="numeric"
            name={name}
            value={value}
            disabled={disabled}
            required={required}
            placeholder={placeholder}
            aria-label={ariaLabel}
            aria-invalid={ariaInvalid}
            aria-describedby={ariaDescribedBy}
            onClick={() => { if (!open) openPopup() }}
            onChange={e => onChange(e.target.value)}
            className="min-w-0 flex-1 bg-transparent pl-2.5 pr-1 text-xs text-foreground num placeholder:text-muted focus:outline-none disabled:cursor-not-allowed"
          />
          <button
            type="button"
            disabled={disabled}
            aria-label={ariaLabel ? `选择${ariaLabel}` : '打开日历'}
            aria-expanded={open}
            onClick={handleToggle}
            className="inline-flex h-full shrink-0 items-center justify-center px-2 text-accent hover:text-accent/80 disabled:cursor-not-allowed cursor-pointer"
          >
            <Calendar className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : (
        <button
          type="button"
          disabled={disabled}
          aria-label={ariaLabel}
          aria-invalid={ariaInvalid}
          aria-describedby={ariaDescribedBy}
          aria-expanded={open}
          onClick={handleToggle}
          className={`inline-flex items-center gap-1.5 h-7 px-2.5 rounded-input border border-border
            bg-elevated hover:border-accent/50 text-xs text-foreground num
            focus:outline-none focus:border-accent/60 transition-colors duration-150
            disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer ${buttonClassName}`}
        >
          <Calendar className="h-3.5 w-3.5 shrink-0 text-accent" />
          <span className={value ? 'truncate' : 'truncate text-muted'}>{displayLabel}</span>
        </button>
      )}

      {/* 弹出日历 — Portal 到 body, 逃逸祖先 overflow 裁剪与 framer-motion transform 包含块 */}
      {createPortal(
        <AnimatePresence>
          {open && pos && (
            <motion.div
              ref={popRef}
              data-date-picker-popup="true"
              initial={{ opacity: 0, y: -4, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -4, scale: 0.97 }}
              transition={{ duration: 0.15, ease: [0.16, 1, 0.3, 1] }}
              style={{ position: 'fixed', top: pos.top, left: pos.left }}
              onClick={e => e.stopPropagation()}
              className="z-[9999] w-[260px] rounded-card border border-border
                bg-surface shadow-[0_8px_30px_rgba(0,0,0,0.4)] p-3"
            >
            {/* 月份导航 */}
            <div className="flex items-center justify-between mb-2">
              <button
                type="button"
                aria-label={showYearPicker ? '上十二年' : '上一月'}
                onClick={showYearPicker ? () => setViewYear(viewYear - 12) : prevMonth}
                className="p-1 rounded-btn hover:bg-elevated text-secondary hover:text-foreground transition-colors"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setShowYearPicker(v => !v)}
                className="text-sm font-medium text-foreground num hover:text-accent transition-colors cursor-pointer"
              >
                {showYearPicker
                  ? `${viewYear - 5} - ${viewYear + 6}`
                  : `${viewYear} 年 ${viewMonth + 1} 月`
                }
              </button>
              <button
                type="button"
                aria-label={showYearPicker ? '下十二年' : '下一月'}
                onClick={showYearPicker ? () => setViewYear(viewYear + 12) : nextMonth}
                className="p-1 rounded-btn hover:bg-elevated text-secondary hover:text-foreground transition-colors"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            {showYearPicker ? (
              /* 年份选择网格 */
              <div className="grid grid-cols-4 gap-1">
                {Array.from({ length: 12 }, (_, i) => viewYear - 5 + i).map(y => {
                  const isSelected = y === selectedYear
                  const isThisYear = y === new Date().getFullYear()
                  return (
                    <button
                      key={y}
                      type="button"
                      onClick={() => {
                        setViewYear(y)
                        setShowYearPicker(false)
                      }}
                      className={`h-8 text-xs rounded-btn transition-colors duration-100
                        ${isSelected ? 'bg-accent text-white font-bold' : ''}
                        ${isThisYear && !isSelected ? 'border border-accent/40' : ''}
                        ${!isSelected ? 'hover:bg-elevated cursor-pointer text-foreground' : ''}
                      `}
                    >
                      {y}
                    </button>
                  )
                })}
              </div>
            ) : (
              <>
                {/* 星期头 */}
                <div className="grid grid-cols-7 text-center text-[10px] text-muted mb-1">
                  {WEEKDAYS.map((w) => (
                    <div key={w}>{w}</div>
                  ))}
                </div>

                {/* 日期格子 */}
                <div className="grid grid-cols-7 gap-px">
                  {cells.map((c, i) => {
                    const isSelected = c.dateStr === value
                    const isToday = c.dateStr === today
                    const hasData = availableSet?.has(c.dateStr) ?? false
                    return (
                      <button
                        key={i}
                        type="button"
                        data-date={c.dateStr}
                        disabled={c.disabled}
                        onClick={() => {
                          if (!c.disabled) {
                            onChange(c.dateStr)
                            setOpen(false)
                          }
                        }}
                        className={`
                          relative flex flex-col items-center justify-center h-7 w-full text-xs rounded-btn transition-colors duration-100
                          ${c.cur ? 'text-foreground' : 'text-muted/40'}
                          ${isSelected ? 'bg-accent text-white font-bold' : ''}
                          ${isToday && !isSelected ? 'border border-accent/40' : ''}
                          ${!isSelected && !c.disabled ? 'hover:bg-elevated' : ''}
                          ${c.disabled ? 'opacity-20 cursor-not-allowed' : 'cursor-pointer'}
                        `}
                      >
                        <span className="leading-none">{c.day}</span>
                        {hasData && (
                          <span
                            className={`mt-0.5 h-1 w-1 rounded-full ${isSelected ? 'bg-white' : 'bg-accent'}`}
                            aria-hidden="true"
                          />
                        )}
                      </button>
                    )
                  })}
                </div>
              </>
            )}

            {(canPickToday || (clearable && !!value)) && (
              <div className="mt-2 flex items-center justify-between border-t border-border/60 pt-2 text-[11px]">
                {canPickToday ? (
                  <button
                    type="button"
                    onClick={() => {
                      onChange(today)
                      setOpen(false)
                    }}
                    className="rounded px-1.5 py-0.5 text-accent hover:bg-elevated cursor-pointer"
                  >
                    今天
                  </button>
                ) : <span />}
                {clearable && !!value && (
                  <button
                    type="button"
                    onClick={() => {
                      onChange('')
                      setOpen(false)
                    }}
                    className="rounded px-1.5 py-0.5 text-secondary hover:bg-elevated hover:text-foreground cursor-pointer"
                  >
                    清除
                  </button>
                )}
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
      , document.body)}
    </div>
  )
}
