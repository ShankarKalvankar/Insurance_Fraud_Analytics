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
      <table className="data-table">
        <thead>
          <tr><th>#</th><th>Node</th><th>Status</th><th>Started</th><th>Duration</th><th>Tokens</th><th>Summary</th></tr>
        </thead>
        <tbody>
          {steps.map((s, i) => (
            <tr key={s.id} className="align-top">
              <td className="text-slate-400 tabular-nums">{i + 1}</td>
              <td className="font-mono text-xs font-medium text-slate-800">{s.node}</td>
              <td className={`whitespace-nowrap ${STYLE[s.status] ?? ''}`}>{TEXT[s.status] ?? s.status}</td>
              <td className="whitespace-nowrap text-slate-600 tabular-nums">{dateTime(s.started_at)}</td>
              <td className="tabular-nums">{s.started_at && s.finished_at ? `${((Date.parse(s.finished_at) - Date.parse(s.started_at)) / 1000).toFixed(2)}s` : '—'}</td>
              <td className="text-slate-600 tabular-nums">{s.tokens ?? '—'}</td>
              <td className="text-slate-700">{s.summary}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
