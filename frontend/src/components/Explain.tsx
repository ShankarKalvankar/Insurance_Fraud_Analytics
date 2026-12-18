import { dateTime, rupees } from '../lib/format'
import type { ClaimEvent, RuleFactor, ShapReason } from '../lib/types'

/**
 * Points each rule adds. Orange = "adds to the risk", the same meaning as the orange SHAP bars next to it.
 * Thin bars on a tint of their own hue, rounded at the data end; the number beside each bar is the only label.
 */
export function RuleFactors({ factors }: { factors: RuleFactor[] }) {
  if (!factors.length) return <p className="text-sm text-slate-500">No rule factors (claim not scored).</p>
  const total = factors.reduce((s, f) => s + f.points, 0)
  return (
    <div>
      <ul className="space-y-3">
        {factors.map((f, i) => (
          <li key={f.factor} className="text-sm">
            <div className="flex items-baseline justify-between gap-2">
              <span className={f.points ? 'font-medium text-slate-800 first-letter:uppercase' : 'text-slate-500 first-letter:uppercase'}>{f.factor.replace(/_/g, ' ').toLowerCase()}</span>
              <span className={`tabular-nums ${f.points ? 'font-semibold text-slate-900' : 'text-slate-400'}`}>{f.points ? `+${f.points}` : '0'}</span>
            </div>
            <div className="mt-1 h-1.5 rounded-full bg-viz-2/12">
              {f.points > 0 && <div className="animate-grow-x h-1.5 origin-left rounded-r-[4px] bg-viz-2" style={{ width: `${Math.min(100, f.points)}%`, animationDelay: `${i * 60}ms` }} />}
            </div>
            <div className="mt-1 text-xs text-slate-500">{f.detail}</div>
          </li>
        ))}
      </ul>
      <p className="mt-3 flex items-baseline justify-between border-t border-slate-100 pt-3 text-sm text-slate-600">
        Rule score <span><strong className="text-base text-slate-900">{Math.min(100, total)}</strong> / 100</span>
      </p>
    </div>
  )
}

/** Contributions are in log-odds: right (orange) pushes the score up, left (blue) pushes it down; grey midline = no effect. */
export function ShapBars({ reasons }: { reasons: ShapReason[] }) {
  if (!reasons.length) return <p className="text-sm text-slate-500">No model explanation (claim not scored).</p>
  const max = Math.max(...reasons.map((r) => Math.abs(r.contribution)), 0.01)
  return (
    <div>
      <div className="mb-2 grid grid-cols-2 text-[11px] text-slate-400" aria-hidden="true">
        <span className="pr-2 text-right">← lowers risk</span><span className="pl-2">raises risk →</span>
      </div>
      <ul className="space-y-3">
        {reasons.map((r, i) => (
          <li key={r.feature} className="text-sm">
            <div className="grid grid-cols-2 items-center">
              <div className="flex h-2.5 justify-end">
                {r.contribution < 0 && <div className="animate-grow-x h-2.5 origin-right rounded-l-[4px] bg-viz-1" style={{ width: `${(Math.abs(r.contribution) / max) * 100}%`, animationDelay: `${i * 60}ms` }} />}
              </div>
              <div className="flex h-2.5 border-l border-slate-300">
                {r.contribution > 0 && <div className="animate-grow-x h-2.5 origin-left rounded-r-[4px] bg-viz-2" style={{ width: `${(r.contribution / max) * 100}%`, animationDelay: `${i * 60}ms` }} />}
              </div>
            </div>
            <div className="mt-1 text-xs text-slate-600">{r.text}</div>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Timeline({ events }: { events: ClaimEvent[] }) {
  if (!events.length) return <p className="text-sm text-slate-500">No events.</p>
  return (
    <ol className="relative ml-1.5 space-y-4 border-l border-slate-200 pl-5">
      {events.map((e, i) => {
        const last = i === events.length - 1
        return (
          <li key={e.event_id} className="relative">
            <span aria-hidden="true" className={`absolute top-1.5 -left-[27px] h-3 w-3 rounded-full ring-4 ring-white ${last ? 'animate-pop bg-brand-600' : 'bg-slate-300'}`} />
            <div className="text-sm font-medium text-slate-800">{e.status}{e.approved_amount != null && <span className="ml-2 font-normal text-slate-600">approved {rupees(e.approved_amount)}</span>}</div>
            <div className="text-xs text-slate-500">{dateTime(e.event_ts)} · {e.source_system}</div>
          </li>
        )
      })}
    </ol>
  )
}
