import { Fragment } from 'react'

const TOKEN_RE = /(\*\*[^*]+\*\*|`[^`]+`)/g

/** 将轻量级 **加粗** 与 `代码` 标记渲染为干净的行内排版。 */
export function RichInline({ text }: { text: string }) {
  const parts = text.split(TOKEN_RE)
  return (
    <>
      {parts.map((part, idx) => {
        if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
          return (
            <strong key={idx} className="font-semibold text-foreground">
              {part.slice(2, -2)}
            </strong>
          )
        }
        if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
          return (
            <code
              key={idx}
              className="mx-0.5 rounded bg-elevated px-1 py-0.5 font-mono text-[11px] text-accent"
            >
              {part.slice(1, -1)}
            </code>
          )
        }
        return <Fragment key={idx}>{part}</Fragment>
      })}
    </>
  )
}
