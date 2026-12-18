import { useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { HeroSlotContext } from '../lib/heroContext'
import { prefersReducedMotion } from '../lib/motion'
import type { RiskBand } from '../lib/types'
import { IconInbox, IconWarning } from './icons'

const BAND: Record<string, { cls: string; mark: string; hint: string }> = {
  High: { cls: 'bg-red-50 text-red-700 ring-red-200', mark: '▲', hint: 'High risk: needs a person to review' },
  Medium: { cls: 'bg-amber-50 text-amber-800 ring-amber-200', mark: '◆', hint: 'Medium risk: worth a look' },
  Low: { cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200', mark: '●', hint: 'Low risk' },
}

/** Colour is never the only signal: every band carries its name AND a distinct shape (▲ High, ◆ Medium, ● Low). */
export function RiskBadge({ band }: { band: RiskBand | string | null | undefined }) {
  if (!band) return <span className="text-xs text-slate-500">Not scored</span>
  const b = BAND[band]
  return (
    <span title={b?.hint} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${b?.cls ?? 'bg-slate-100 text-slate-700 ring-slate-200'}`}>
      {b && <span aria-hidden="true" className="text-[9px] leading-none">{b.mark}</span>}
      {band}
    </span>
  )
}

type Tone = 'slate' | 'blue' | 'red' | 'amber' | 'emerald'
const TONE: Record<Tone, string> = {
  slate: 'bg-slate-100 text-slate-700 ring-slate-200',
  blue: 'bg-blue-50 text-blue-700 ring-blue-200',
  red: 'bg-red-50 text-red-700 ring-red-200',
  amber: 'bg-amber-50 text-amber-800 ring-amber-200',
  emerald: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
}

/** A small label. Tone is decoration; the text always says what it means. */
export function Badge({ tone = 'slate', children, className = '' }: { tone?: Tone; children: ReactNode; className?: string }) {
  return <span className={`inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset ${TONE[tone]} ${className}`}>{children}</span>
}

/** The page title row: heading, one line on what the page is for, and the page's main actions on the right.
 *  Inside the app shell it renders on the dark band at the top (a portal into Layout's band), so its text is light in
 *  both themes. With `overlap` (the default) the page's first block moves up to sit across the band's lower edge, so
 *  that block must be solid (a card, a table, a skeleton): text placed straight on the band would be dark on dark.
 *  `eyebrow` is a line above the title (e.g. a back link); `meta` sits next to the title (e.g. badges); `children` go
 *  on the band under the title (e.g. glass stat tiles), and pages that use them pass overlap={false}. */
export function PageHeader({ title, description, actions, eyebrow, meta, overlap = true, children }: {
  title: ReactNode; description?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode; meta?: ReactNode; overlap?: boolean
  children?: ReactNode
}) {
  const slot = useContext(HeroSlotContext)
  const body = (
    <div className={`pt-7 ${overlap ? 'pb-[5.75rem]' : 'pb-9'}`}>
      {/* only the title row fades in: a fading parent would switch off the blur behind glass tiles */}
      <div className="animate-fade-up flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="min-w-0">
          {eyebrow && <div className="hero-text mb-2 text-[13px] text-hero-muted">{eyebrow}</div>}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <h1 className="hero-text text-[26px] leading-tight font-semibold tracking-tight text-shell-strong">{title}</h1>
            {meta}
          </div>
          {description && <p className="hero-text mt-2 max-w-3xl text-[15px] leading-relaxed text-hero-muted">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children && <div className="mt-6">{children}</div>}
    </div>
  )
  if (slot === undefined) return <div className="page-hero rounded-xl bg-shell px-6">{body}</div> // no shell (tests): a dark block in place
  if (slot === null) return null
  return (
    <>
      {createPortal(body, slot)}
      {/* pulls the next block up by 5rem (main's 1.5rem top padding + 3.5rem into the band) */}
      {overlap && <div aria-hidden="true" className="-mb-20" />}
    </>
  )
}

export function Card({ title, subtitle, children, right, className = '', bodyClassName = '' }: {
  title?: ReactNode; subtitle?: ReactNode; children: ReactNode; right?: ReactNode; className?: string; bodyClassName?: string
}) {
  return (
    <section className={`rounded-xl border border-slate-200/80 bg-white shadow-card ${className}`}>
      {(title || right) && (
        <header className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-slate-100 px-5 py-3.5">
          <div className="min-w-0">
            {title && <h2 className="text-sm font-semibold text-slate-900">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          {right}
        </header>
      )}
      <div className={`p-5 ${bodyClassName}`}>{children}</div>
    </section>
  )
}

const NUMBER_IN_TEXT = /^(\D*?)(-?\d[\d,]*(?:\.\d+)?)(.*)$/s

/**
 * A number that counts up once when it first appears ("1,284", "93.5", "41%", "₹4.2 Cr").
 * The final text is exactly the given text. If the value changes (a slider moves), the new value shows at once.
 */
export function CountUp({ value }: { value: string }) {
  const [shown, setShown] = useState<string | null>(null)
  const first = useRef(value)
  const raf = useRef(0)
  useEffect(() => {
    const m = NUMBER_IN_TEXT.exec(first.current)
    if (!m || prefersReducedMotion()) return
    const [, pre, raw, post] = m
    const target = Number(raw.replace(/,/g, ''))
    const decimals = raw.split('.')[1]?.length ?? 0
    const grouped = raw.includes(',')
    const fmt = (x: number) => (grouped ? x.toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) : x.toFixed(decimals))
    const t0 = performance.now()
    const tick = (t: number) => {
      const k = Math.min(1, (t - t0) / 900)
      setShown(k < 1 ? `${pre}${fmt(target * (1 - Math.pow(1 - k, 3)))}${post}` : null)
      if (k < 1) raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf.current)
  }, [])
  useEffect(() => {
    if (value === first.current) return
    cancelAnimationFrame(raf.current)
    setShown(null)
  }, [value])
  return <>{shown ?? value}</>
}

/** A 12-point trend line in a quiet grey; the latest point in the accent colour. Decorative (the tile says the value).
 *  It shrinks (keeping its shape) when the tile is narrow, so the number never gets cut. */
export function Sparkline({ data, onDark = false }: { data: number[]; onDark?: boolean }) {
  const pts = data.slice(-12)
  if (pts.length < 2) return null
  const w = 96, h = 30, pad = 3
  const min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1
  const xy = pts.map((v, i) => [pad + (i * (w - 2 * pad)) / (pts.length - 1), h - pad - ((v - min) / span) * (h - 2 * pad)])
  const d = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const [lx, ly] = xy[xy.length - 1]
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width={w} height={h} aria-hidden="true" className="h-auto max-w-full min-w-0 shrink overflow-visible">
      <path d={d} pathLength={1} fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round"
        className={`draw-in ${onDark ? 'text-[#8ea3c7]' : 'text-slate-400'}`} />
      <circle cx={lx} cy={ly} r={3.5} className={`animate-pop [animation-delay:900ms] ${onDark ? 'fill-brand-400' : 'fill-brand-500'}`}
        stroke={onDark ? '#0b1324' : 'var(--color-white)'} strokeWidth={2} />
    </svg>
  )
}

const ICON_TONE: Record<Tone, string> = {
  slate: 'bg-slate-100 text-slate-600', blue: 'bg-blue-50 text-blue-600', red: 'bg-red-50 text-red-600',
  amber: 'bg-amber-50 text-amber-600', emerald: 'bg-emerald-50 text-emerald-600',
}
// the same tones as tinted glass, for tiles on the dark band (literal colours: the band does not change with the theme)
const GLASS_TONE: Record<Tone, string> = {
  slate: 'bg-[rgb(255_255_255/0.08)] text-[#cbd5e1]', blue: 'bg-[rgb(59_130_246/0.2)] text-[#93c5fd]',
  red: 'bg-[rgb(239_68_68/0.2)] text-[#fca5a5]', amber: 'bg-[rgb(245_158_11/0.2)] text-[#fcd34d]',
  emerald: 'bg-[rgb(16_185_129/0.2)] text-[#6ee7b7]',
}

/** Stat tile: label (sentence case), value, optional hint, icon and trend. With `to`, the whole tile is a link.
 *  `glass` draws it see-through for the dark band at the top of a page (see PageHeader's children). */
export function Stat({ label, value, hint, icon, tone = 'slate', trend, to, glass = false }: {
  label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: Tone; trend?: number[]; to?: string; glass?: boolean
}) {
  const muted = glass ? 'text-hero-muted' : 'text-slate-500'
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <div className={`text-[13px] font-medium ${muted}`}>{label}</div>
        {icon && <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg ${(glass ? GLASS_TONE : ICON_TONE)[tone]}`}>{icon}</span>}
      </div>
      <div className="mt-1.5 flex items-end justify-between gap-3">
        {/* with a trend line the number keeps its width and the line shrinks; without one a long value is cut with … */}
        <div className={`${trend ? 'shrink-0' : 'min-w-0 truncate'} text-2xl font-semibold tracking-tight ${glass ? 'text-shell-strong' : 'text-slate-900'}`}>
          {typeof value === 'string' ? <CountUp value={value} /> : value}
        </div>
        {trend && <Sparkline data={trend} onDark={glass} />}
      </div>
      {hint && <div className={`mt-1 text-xs ${muted}`}>{hint}</div>}
    </>
  )
  const cls = glass ? 'glass block rounded-xl p-4' : 'block rounded-xl border border-slate-200/80 bg-white p-4 shadow-card'
  if (to) {
    const hover = glass ? 'glass-link' : 'hover:border-slate-300 hover:shadow-raised'
    return (
      <Link to={to} className={`${cls} group transition-[transform,box-shadow,border-color,background-color] duration-200 hover:-translate-y-0.5 ${hover}`}>
        {body}
      </Link>
    )
  }
  return <div className={cls}>{body}</div>
}

/** A row of buttons where exactly one is on (aria-pressed), drawn as a segmented control. */
export function Segmented<T extends string>({ label, options, value, onChange, size = 'md' }: {
  label: string; options: readonly (readonly [T, ReactNode])[]; value: T; onChange: (v: T) => void; size?: 'sm' | 'md'
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-0.5 rounded-lg bg-slate-100 p-0.5 ring-1 ring-slate-200/70 ring-inset">
      {options.map(([k, text]) => (
        <button key={k} type="button" aria-pressed={value === k} onClick={() => onChange(k)}
          className={`rounded-md font-medium transition-all duration-200 ${size === 'sm' ? 'px-2 py-0.5 text-xs' : 'px-3 py-1 text-sm'} ${value === k ? 'bg-white text-slate-900 shadow-sm ring-1 ring-slate-200/80' : 'text-slate-600 hover:text-slate-900'}`}>
          {text}
        </button>
      ))}
    </div>
  )
}

/** One grey block with a soft shimmer (still while the page loads). Decorative: the status text is for screen readers. */
export function Skeleton({ className = '' }: { className?: string }) {
  return <div aria-hidden="true" className={`skeleton ${className}`} />
}

/** Loading placeholder shaped like the content that is coming (cards + rows), with an accessible status message.
 *  tiles={false} leaves out the row of stat-tile placeholders (when the band shows glass placeholders instead). */
export function Spinner({ text = 'Loading…', rows = 5, tiles = true }: { text?: string; rows?: number; tiles?: boolean }) {
  return (
    <div role="status" aria-live="polite" className="animate-fade-in space-y-3 py-2">
      <span className="sr-only">{text}</span>
      {tiles && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20 rounded-xl" />)}
        </div>
      )}
      <div className="space-y-2.5 rounded-xl border border-slate-200/80 bg-white p-5">
        {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={`h-4 ${i % 3 === 2 ? 'w-2/3' : ''}`} />)}
      </div>
    </div>
  )
}

const GLASS_GRID = 'grid grid-cols-2 gap-3 lg:grid-cols-4' // two across, four from 1024 px

/** The row of glass stat tiles on the dark band (PageHeader children); the tiles enter one after another. */
export function GlassTiles({ children }: { children: ReactNode }) {
  return <div className={`stagger ${GLASS_GRID}`}>{children}</div>
}

/** Glass placeholders for stat tiles on the dark band while the numbers load (decorative; the page's Spinner
 *  carries the status message). */
export function GlassStatSkeletons({ count = 4 }: { count?: number }) {
  return (
    <div aria-hidden="true" className={GLASS_GRID}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="glass rounded-xl p-4">
          <div className="skeleton-glass h-3.5 w-24 max-w-full" />
          <div className="skeleton-glass mt-3 h-7 w-20" />
          <div className="skeleton-glass mt-2.5 h-3 w-36 max-w-full" />
        </div>
      ))}
    </div>
  )
}

/** A friendly "nothing here" box, optionally with the next step. */
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="animate-fade-in rounded-xl border border-dashed border-slate-300 bg-white px-6 py-10 text-center">
      <span className="mx-auto mb-3 grid h-11 w-11 place-items-center rounded-full bg-slate-100 text-slate-400"><IconInbox /></span>
      <p className="text-sm font-medium text-slate-800">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">{children}</p>}
    </div>
  )
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : String(error)
  return (
    <div role="alert" className="animate-fade-in flex gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
      <IconWarning className="mt-0.5 h-5 w-5 shrink-0 text-red-500" />
      <div className="min-w-0">
        <p className="font-semibold">Something went wrong</p>
        <p className="mt-0.5 break-words">{msg}</p>
        {retry && <button onClick={retry} className="btn btn-sm btn-danger-outline mt-2">Try again</button>}
      </div>
    </div>
  )
}

export function KV({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-4 gap-y-2 text-sm">
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500">{k}</dt>
          <dd className="min-w-0 font-medium break-words text-slate-800">{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}

/** A table-view twin for a chart: the same numbers as rows, one click away. */
export function TableView({ caption, head, rows }: { caption: string; head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="group mt-3 text-sm">
      <summary className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-800">
        <span className="transition-transform duration-200 group-open:rotate-90" aria-hidden="true">›</span> Table view
      </summary>
      <div className="animate-slide-down mt-2 max-h-72 overflow-auto rounded-lg border border-slate-200">
        <table className="data-table">
          <caption className="sr-only">{caption}</caption>
          <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={j ? 'text-right tabular-nums' : ''}>{c}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details>
  )
}
