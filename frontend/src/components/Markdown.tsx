import type { ReactNode } from 'react'

/** Tiny markdown for the case report: #/## headings, "- " bullets, **bold**, _italic_. Everything is rendered as text (no HTML). */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|_[^_]+_)/g).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>
    if (part.startsWith('_') && part.endsWith('_') && part.length > 2) return <em key={i}>{part.slice(1, -1)}</em>
    return part
  })
}

export default function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = []
  let bullets: string[] = []
  const flush = (k: number) => {
    if (bullets.length) {
      out.push(<ul key={`u${k}`} className="ml-5 list-disc space-y-1 marker:text-slate-400">{bullets.map((b, i) => <li key={i}>{inline(b)}</li>)}</ul>)
      bullets = []
    }
  }
  text.split('\n').forEach((line, k) => {
    if (line.startsWith('- ')) return void bullets.push(line.slice(2))
    flush(k)
    if (line.startsWith('## ')) out.push(<h3 key={k} className="mt-4 border-b border-slate-100 pb-1 text-[13px] font-semibold text-slate-900">{inline(line.slice(3))}</h3>)
    else if (line.startsWith('# ')) out.push(<h2 key={k} className="text-base font-semibold text-slate-900">{inline(line.slice(2))}</h2>)
    else if (line.trim()) out.push(<p key={k}>{inline(line.trim())}</p>)
  })
  flush(-1)
  return <div className="space-y-1.5 text-sm leading-relaxed text-slate-700">{out}</div>
}
