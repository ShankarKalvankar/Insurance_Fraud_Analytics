import { dateTime, rupees } from '../lib/format'
import type { ClaimEvent, RuleFactor, ShapReason } from '../lib/types'

export function RuleFactors({ factors }: { factors: RuleFactor[] }) {
  if (!factors.length) return <p className="text-sm text-slate-500">No rule factors (claim not scored).</p>
  const total = factors.reduce((s, f) => s + f.points, 0)
  return (
    <div>
      <ul className="space-y-2">
        {factors.map((f) => (
          <li key={f.factor} className="text-sm">
            <div className="flex justify-between">
              <span className={f.points ? 'font-medium' : 'text-slate-500'}>{f.factor.replace(/_/g, ' ').toLowerCase()}</span>
              <span className="tabular-nums">{f.points ? `+${f.points}` : '0'}</span>
            </div>
            <div className="mt-0.5 h-1.5 rounded bg-slate-100"><div className="h-1.5 rounded bg-orange-500" style={{ width: `${Math.min(100, f.points)}%` }} /></div>
            <div className="mt-0.5 text-xs text-slate-500">{f.detail}</div>
          </li>
        ))}
      </ul>
      <p className="mt-2 border-t border-slate-100 pt-2 text-sm">Rule score: <strong>{Math.min(100, total)}</strong> / 100</p>
    </div>
  )
}

/** Contributions are in log-odds: right (orange) pushes the score up, left (blue) pushes it down. */
export function ShapBars({ reasons }: { reasons: ShapReason[] }) {
  if (!reasons.length) return <p className="text-sm text-slate-500">No model explanation (claim not scored).</p>
  const max = Math.max(...reasons.map((r) => Math.abs(r.contribution)), 0.01)
  return (
    <ul className="space-y-2">
      {reasons.map((r) => (
        <li key={r.feature} className="text-sm">
          <div className="grid grid-cols-2 items-center">
            <div className="flex h-3 justify-end">
              {r.contribution < 0 && <div className="h-3 rounded-l bg-blue-500" style={{ width: `${(Math.abs(r.contribution) / max) * 100}%` }} />}
            </div>
            <div className="flex h-3 border-l border-slate-300">
              {r.contribution > 0 && <div className="h-3 rounded-r bg-orange-500" style={{ width: `${(r.contribution / max) * 100}%` }} />}
            </div>
          </div>
          <div className="mt-0.5 text-xs text-slate-600">{r.text}</div>
        </li>
      ))}
    </ul>
  )
}

export function Timeline({ events }: { events: ClaimEvent[] }) {
  if (!events.length) return <p className="text-sm text-slate-500">No events.</p>
  return (
    <ol className="relative ml-2 border-l border-slate-200">
      {events.map((e) => (
        <li key={e.event_id} className="mb-3 ml-4">
          <span className="absolute -left-1.5 mt-1.5 h-3 w-3 rounded-full border-2 border-white bg-slate-500" />
          <div className="text-sm font-medium">{e.status}{e.approved_amount != null && <span className="ml-2 font-normal text-slate-600">approved {rupees(e.approved_amount)}</span>}</div>
          <div className="text-xs text-slate-500">{dateTime(e.event_ts)} · {e.source_system}</div>
        </li>
      ))}
    </ol>
  )
}
