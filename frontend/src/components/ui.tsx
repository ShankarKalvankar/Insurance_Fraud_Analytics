import type { ReactNode } from 'react'
import type { RiskBand } from '../lib/types'

const BAND: Record<string, { cls: string; mark: string; hint: string }> = {
  High: { cls: 'bg-red-100 text-red-800 ring-red-200', mark: '▲', hint: 'High risk: needs a person to review' },
  Medium: { cls: 'bg-amber-100 text-amber-800 ring-amber-200', mark: '◆', hint: 'Medium risk: worth a look' },
  Low: { cls: 'bg-emerald-100 text-emerald-800 ring-emerald-200', mark: '●', hint: 'Low risk' },
}

/** Colour is never the only signal: every band carries its name AND a distinct shape (▲ High, ◆ Medium, ● Low). */
export function RiskBadge({ band }: { band: RiskBand | string | null | undefined }) {
  if (!band) return <span className="text-slate-500">Not scored</span>
  const b = BAND[band]
  return (
    <span title={b?.hint} className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${b?.cls ?? ''}`}>
      {b && <span aria-hidden="true" className="text-[9px] leading-none">{b.mark}</span>}
      {band}
    </span>
  )
}

export function Card({ title, children, right }: { title?: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      {(title || right) && (
        <header className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-700">{title}</h2>
          {right}
        </header>
      )}
      {children}
    </section>
  )
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  )
}

/** One grey block that pulses (still while the page loads). Decorative: the status text is for screen readers. */
export function Skeleton({ className = '' }: { className?: string }) {
  return <div aria-hidden="true" className={`skeleton ${className}`} />
}

/** Loading placeholder shaped like the content that is coming (cards + rows), with an accessible status message. */
export function Spinner({ text = 'Loading…', rows = 5 }: { text?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="space-y-3 py-2">
      <span className="sr-only">{text}</span>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-16" />)}
      </div>
      <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-4">
        {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-4" />)}
      </div>
    </div>
  )
}

/** A friendly "nothing here" box, optionally with the next step. */
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
      <p className="text-sm font-medium text-slate-700">{title}</p>
      {children && <p className="mt-1 text-sm text-slate-500">{children}</p>}
    </div>
  )
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : String(error)
  return (
    <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-4 text-sm text-red-800">
      <p className="font-medium">Something went wrong</p>
      <p className="mt-1">{msg}</p>
      {retry && (
        <button onClick={retry} className="mt-2 rounded border border-red-300 bg-white px-2 py-1 text-xs hover:bg-red-100">
          Try again
        </button>
      )}
    </div>
  )
}

export function KV({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500">{k}</dt>
          <dd className="font-medium text-slate-800">{v ?? '—'}</dd>
        </div>
      ))}
    </dl>
  )
}
