import type {
  JournalMarketSnapshot,
  JournalSections,
  JournalTomorrowPlan,
  PlanVerdict,
} from '@/lib/api'

export const DEFAULT_SECTIONS: JournalSections = {
  market_read: '',
  trade_attribution: '',
  lessons: '',
  tomorrow_outlook: '',
}

export const VERDICT_META: Record<
  PlanVerdict,
  { label: string; cls: string; activeCls: string }
> = {
  pending: {
    label: '待核验',
    cls: 'border-border bg-elevated text-secondary hover:text-foreground',
    activeCls: 'border-border bg-elevated text-foreground font-medium',
  },
  matched: {
    label: '符合预期',
    cls: 'border-border bg-elevated text-secondary hover:text-emerald-700 dark:hover:text-emerald-400',
    activeCls: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 font-medium',
  },
  exceeded: {
    label: '超预期',
    cls: 'border-border bg-elevated text-secondary hover:text-rose-700 dark:hover:text-rose-400',
    activeCls: 'border-rose-500/40 bg-rose-500/15 text-rose-700 dark:text-rose-400 font-medium',
  },
  missed: {
    label: '不及预期',
    cls: 'border-border bg-elevated text-secondary hover:text-amber-700 dark:hover:text-amber-400',
    activeCls: 'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-400 font-medium',
  },
  untriggered: {
    label: '未触发',
    cls: 'border-border bg-elevated text-secondary hover:text-foreground',
    activeCls: 'border-slate-500/40 bg-slate-500/15 text-slate-700 dark:text-slate-300 font-medium',
  },
}

export const GOOD_BEHAVIOR_SET = new Set([
  '知行合一',
  '严守止损',
  '空仓避险',
  '逻辑兑现止盈',
  '分批建仓',
])

export function fmtPctSigned(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return '—'
  const sign = v > 0 ? '+' : ''
  return `${sign}${v.toFixed(digits)}%`
}

export function fmtAmountYi(yuan: number | null | undefined): string {
  if (yuan == null || Number.isNaN(yuan) || yuan <= 0) return '—'
  const yi = yuan / 1e8
  if (yi >= 10000) return `${(yi / 10000).toFixed(2)}万亿`
  return `${yi.toFixed(0)}亿`
}

export function disciplineBadgeCls(score: number): string {
  if (score >= 4) return 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
  if (score === 3) return 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400'
  return 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-400'
}

export function pctColorCls(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return 'text-secondary'
  if (v > 0) return 'text-bull'
  if (v < 0) return 'text-bear'
  return 'text-secondary'
}

/** 将 AI 流式生成的四段式 Markdown 拆分为结构化字段，并尽量抽取 If-Then 条件行。 */
export function parseDraftIntoSections(markdown: string): {
  sections: JournalSections
  extractedPlans: JournalTomorrowPlan[]
} {
  const clean = markdown.trim()
  if (!clean) {
    return { sections: { ...DEFAULT_SECTIONS }, extractedPlans: [] }
  }

  const parts = clean.split(/(?=^##\s*\d+[.、]\s*)/m)
  const sections: JournalSections = { ...DEFAULT_SECTIONS }
  let matchedAnyHeading = false

  for (const rawBlock of parts) {
    const block = rawBlock.trim()
    if (!block) continue
    const nl = block.indexOf('\n')
    const header = (nl >= 0 ? block.slice(0, nl) : block).trim()
    const body = (nl >= 0 ? block.slice(nl + 1) : '').trim()

    if (/^##\s*1[.、]|盘面|情绪周期/i.test(header)) {
      sections.market_read = body
      matchedAnyHeading = true
    } else if (/^##\s*2[.、]|操作|持仓归因/i.test(header)) {
      sections.trade_attribution = body
      matchedAnyHeading = true
    } else if (/^##\s*3[.、]|得失|错题|反思/i.test(header)) {
      sections.lessons = body
      matchedAnyHeading = true
    } else if (/^##\s*4[.、]|明日|预案/i.test(header)) {
      sections.tomorrow_outlook = body
      matchedAnyHeading = true
    }
  }

  if (!matchedAnyHeading) {
    sections.market_read = clean
  }

  const extractedPlans: JournalTomorrowPlan[] = []
  if (sections.tomorrow_outlook) {
    const lines = sections.tomorrow_outlook.split('\n')
    lines.forEach((line, idx) => {
      const m = line.match(/若(.+?)[，,、\s]*(?:则|→|->|=>)(.+)/)
      if (m) {
        const condition = m[1].replace(/^[-*\s•]+/, '').trim()
        const action = m[2].trim()
        if (condition && action) {
          extractedPlans.push({
            id: `ai_${Date.now()}_${idx}`,
            target: '',
            condition,
            action,
          })
        }
      }
    })
  }

  return { sections, extractedPlans }
}

/** 前端即时拼装单日复盘 Markdown（不依赖是否已保存）。 */
export function buildLocalMarkdown(
  tradeDate: string,
  draft: {
    title: string
    market_cycle: string
    market_difficulty: string
    mindset: string
    discipline_score: number
    behavior_tags: string[]
    sections: JournalSections
    tomorrow_plans: JournalTomorrowPlan[]
    prev_plan_date: string | null
    prev_plan_verdicts: { target: string; condition: string; action: string; verdict: PlanVerdict; note: string }[]
    trade_notes: { symbol: string; name: string; quality: string; pnl_pct?: number | null; note: string }[]
    knowledge_links: { category: string; article_id: string; title: string }[]
  },
  snapshot?: JournalMarketSnapshot | null,
): string {
  const lines: string[] = [
    `# ${tradeDate} 交易复盘总结${draft.title ? ` · ${draft.title}` : ''}`,
    '',
    `- **情绪周期**: ${draft.market_cycle} | **行情难度**: ${draft.market_difficulty}`,
    `- **交易心态**: ${draft.mindset} | **纪律评分**: ${'★'.repeat(draft.discipline_score)}${'☆'.repeat(5 - draft.discipline_score)} (${draft.discipline_score}/5)`,
  ]
  if (draft.behavior_tags.length > 0) {
    lines.push(`- **行为标签**: ${draft.behavior_tags.join(', ')}`)
  }
  if (snapshot) {
    const indices = (snapshot.indices ?? [])
      .filter(i => i.change_pct != null)
      .map(i => `${i.name || i.symbol} ${fmtPctSigned(i.change_pct)}`)
      .join(' / ')
    lines.push(
      '',
      '## 客观盘面快照',
      `- 指数: ${indices || '—'} | 两市成交: ${fmtAmountYi(snapshot.amount_total)} | 涨跌家数: ${snapshot.breadth.up}↑ / ${snapshot.breadth.down}↓`,
      `- 涨停 ${snapshot.limit.limit_up} / 跌停 ${snapshot.limit.limit_down} / 炸板 ${snapshot.limit.broken} / 最高连板 ${snapshot.limit.max_boards} | 情绪分: ${snapshot.emotion.score ?? '—'} (${snapshot.emotion.label})`,
    )
  }
  if (draft.prev_plan_verdicts.length > 0) {
    lines.push('', `## 前日预案验真 (${draft.prev_plan_date ?? '前序计划'})`)
    for (const v of draft.prev_plan_verdicts) {
      const lbl = VERDICT_META[v.verdict]?.label ?? v.verdict
      const tgt = v.target ? `[${v.target}] ` : ''
      lines.push(`- **${lbl}** · ${tgt}若 ${v.condition} → ${v.action}${v.note ? `（偏差说明：${v.note}）` : ''}`)
    }
  }
  lines.push(
    '',
    '## 1. 今日盘面与情绪周期定性',
    draft.sections.market_read || '（待补充）',
    '',
    '## 2. 今日操作与持仓归因',
    draft.sections.trade_attribution || '（待补充）',
  )
  for (const tn of draft.trade_notes) {
    const q = tn.quality === 'good' ? '好交易' : tn.quality === 'bad' ? '坏交易' : '记录'
    const pnl = tn.pnl_pct != null ? ` (${fmtPctSigned(tn.pnl_pct)})` : ''
    lines.push(`- [${q}] ${tn.name || tn.symbol} ${tn.symbol}${pnl}: ${tn.note}`)
  }
  lines.push(
    '',
    '## 3. 得失与错题反思',
    draft.sections.lessons || '（待补充）',
    '',
    '## 4. 明日推演与 If-Then 预案',
    draft.sections.tomorrow_outlook || '（待补充）',
  )
  for (const p of draft.tomorrow_plans) {
    const tgt = p.target ? `[${p.target}] ` : ''
    lines.push(`- ${tgt}若 ${p.condition || '—'} → 则 ${p.action || '—'}`)
  }
  if (draft.knowledge_links.length > 0) {
    lines.push('', '## 关联投研知识')
    for (const kl of draft.knowledge_links) {
      lines.push(`- ${kl.title} (/knowledge/${kl.category}?article=${kl.article_id})`)
    }
  }
  lines.push('')
  return lines.join('\n')
}
