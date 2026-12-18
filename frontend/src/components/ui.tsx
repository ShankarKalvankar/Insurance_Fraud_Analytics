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
 *  Inside the app shell it renders on the dark photo band at the top (a portal into Layout's band), so its text is
 *  light in both themes. With `overlap` (the default) the page's first block moves up to sit across the band's lower
 *  edge, so that block must be solid (a card, a table, a skeleton): text placed straight on the band would be dark on
 *  dark. `eyebrow` is a line above the title (e.g. a back link); `meta` sits next to the title (e.g. badges). */
export function PageHeader({ title, description, actions, eyebrow, meta, overlap = true }: {
  title: ReactNode; description?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode; meta?: ReactNode; overlap?: boolean
}) {
  const slot = useContext(HeroSlotContext)
  const body = (
    <div className={`animate-fade-up flex flex-wrap items-end justify-between gap-x-6 gap-y-4 pt-7 ${overlap ? 'pb-[5.75rem]' : 'pb-9'}`}>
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

/** A 12-point trend line in a quiet grey; the latest point in the accent colour. Decorative (the tile says the value). */
export function Sparkline({ data }: { data: number[] }) {
  const pts = data.slice(-12)
  if (pts.length < 2) return null
  const w = 96, h = 30, pad = 3
  const min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1
  const xy = pts.map((v, i) => [pad + (i * (w - 2 * pad)) / (pts.length - 1), h - pad - ((v - min) / span) * (h - 2 * pad)])
  const d = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const [lx, ly] = xy[xy.length - 1]
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width={w} height={h} aria-hidden="true" className="shrink-0 overflow-visible">
      <path d={d} pathLength={1} fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" className="draw-in text-slate-400" />
      <circle cx={lx} cy={ly} r={3.5} className="animate-pop fill-brand-500 [animation-delay:900ms]" stroke="var(--color-white)" strokeWidth={2} />
    </svg>
  )
}

const ICON_TONE: Record<Tone, string> = {
  slate: 'bg-slate-100 text-slate-600', blue: 'bg-blue-50 text-blue-600', red: 'bg-red-50 text-red-600',
  amber: 'bg-amber-50 text-amber-600', emerald: 'bg-emerald-50 text-emerald-600',
}

/** Stat tile: label (sentence case), value, optional hint, icon and trend. With `to`, the whole tile is a link. */
export function Stat({ label, value, hint, icon, tone = 'slate', trend, to }: {
  label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: Tone; trend?: number[]; to?: string
}) {
  const body = (
    <>
      <div className="flex items-start justify-between gap-2">
        <div className="text-[13px] font-medium text-slate-500">{label}</div>
        {icon && <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-lg ${ICON_TONE[tone]}`}>{icon}</span>}
      </div>
      <div className="mt-1.5 flex items-end justify-between gap-3">
        <div className="min-w-0 truncate text-2xl font-semibold tracking-tight text-slate-900">{typeof value === 'string' ? <CountUp value={value} /> : value}</div>
        {trend && <Sparkline data={trend} />}
      </div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </>
  )
  const cls = 'block rounded-xl border border-slate-200/80 bg-white p-4 shadow-card'
  if (to) {
    return (
      <Link to={to} className={`${cls} group transition-[transform,box-shadow,border-color] duration-200 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-raised`}>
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

/** Loading placeholder shaped like the content that is coming (cards + rows), with an accessible status message. */
export function Spinner({ text = 'Loading…', rows = 5 }: { text?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="animate-fade-in space-y-3 py-2">
      <span className="sr-only">{text}</span>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20 rounded-xl" />)}
      </div>
      <div className="space-y-2.5 rounded-xl border border-slate-200/80 bg-white p-5">
        {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className={`h-4 ${i % 3 === 2 ? 'w-2/3' : ''}`} />)}
      </div>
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
