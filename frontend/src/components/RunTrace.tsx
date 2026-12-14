import { dateTime } from '../lib/format'
import type { RunStep } from '../lib/types'

const STYLE: Record<string, string> = {
  ok: 'text-emerald-700', failed: 'text-red-700 font-semibold', skipped: 'text-slate-500', waiting_for_approval: 'text-amber-700',
}
const TEXT: Record<string, string> = { ok: '✓ ok', failed: '✕ failed', skipped: '– skipped', waiting_for_approval: '⏸ waiting for approval' }

/** Node-by-node trace of a run, as stored. */
export function RunTrace({ steps }: { steps: RunStep[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase text-slate-500">
          <tr><th className="py-1 pr-3">#</th><th className="pr-3">Node</th><th className="pr-3">Status</th><th className="pr-3">Started</th><th className="pr-3">Duration</th><th className="pr-3">Tokens</th><th>Summary</th></tr>
        </thead>
        <tbody>
          {steps.map((s, i) => (
            <tr key={s.id} className="border-t border-slate-100 align-top">
              <td className="py-1 pr-3 text-slate-400">{i + 1}</td>
              <td className="pr-3 font-medium">{s.node}</td>
              <td className={`pr-3 ${STYLE[s.status] ?? ''}`}>{TEXT[s.status] ?? s.status}</td>
              <td className="pr-3 tabular-nums">{dateTime(s.started_at)}</td>
              <td className="pr-3 tabular-nums">{s.started_at && s.finished_at ? `${((Date.parse(s.finished_at) - Date.parse(s.started_at)) / 1000).toFixed(2)}s` : '—'}</td>
              <td className="pr-3 tabular-nums">{s.tokens ?? '—'}</td>
              <td className="text-slate-700">{s.summary}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
