import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api, qs } from '../lib/api'
import { dateTime } from '../lib/format'
import type { Paged, ReportHandoff, Run } from '../lib/types'
import Pager from '../components/Pager'
import { StatusBadge } from '../components/RunView'
import { ACTION_LABEL, cap, duration } from '../lib/runUi'
import { Empty, ErrorBox, RiskBadge, Spinner } from '../components/ui'

/** Reports sent to a person or team inside the app, newest first. */
function SentReports() {
  const q = useQuery({ queryKey: ['reports-sent'], queryFn: () => api<{ items: ReportHandoff[] }>('/reports/sent?limit=50') })
  return (
    <section aria-label="Sent reports" className="space-y-2">
      <h2 className="text-base font-semibold">Sent reports</h2>
      {q.isPending && <Spinner rows={2} />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty title="No reports sent yet.">Open a claim with a finished investigation and press Send on its case report.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
              <tr><th className="px-3 py-2">Sent</th><th>Claim</th><th>Run</th><th>How</th><th>To</th><th>By</th><th className="pr-3">Note</th></tr>
            </thead>
            <tbody>
              {q.data.items.map((h) => (
                <tr key={h.id} className="border-t border-slate-100">
                  <td className="px-3 py-2 tabular-nums whitespace-nowrap">{dateTime(h.sent_at)}</td>
                  <td><Link className="hover:underline" to={`/claims/${h.claim_id}`}>{h.claim_id}</Link></td>
                  <td><Link className="text-sky-800 hover:underline" to={`/runs/${h.run_id}`}>{h.run_id}</Link></td>
                  <td>{h.channel === 'email' ? '✉ Email' : 'In app'}</td>
                  <td>{h.sent_to}</td>
                  <td>{h.sent_by}</td>
                  <td className="pr-3 text-slate-600">{h.note || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

const STATUSES = ['running', 'waiting_for_approval', 'completed', 'failed', 'cleared']
const PAGE = 25
export default function Runs() {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? ''
  const page = Number(params.get('page') ?? 1)
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v)
    else p.delete(k)
    if (k !== 'page') p.delete('page')
    setParams(p, { replace: true })
  }
  const q = useQuery({
    queryKey: ['runs', status, page],
    queryFn: () => api<Paged<Run>>(`/runs${qs({ status, page, page_size: PAGE })}`),
    refetchInterval: 5000,
  })
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Agent runs</h1>
        <label className="text-sm">Status{' '}
          <select value={status} onChange={(e) => set('status', e.target.value)} className="rounded border border-slate-300 bg-white px-2 py-1">
            <option value="">All</option>
            {STATUSES.map((s) => <option key={s} value={s}>{cap(s.replace(/_/g, ' '))}</option>)}
          </select>
        </label>
      </div>
      {q.isPending && <Spinner />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && (
        <Empty title="No runs yet.">Open a claim and press Investigate, or replay a live claim.</Empty>
      )}
      {q.data && q.data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                <tr><th className="px-3 py-2">Run</th><th>Claim</th><th>Status</th><th>Started</th><th>Duration</th><th>Verdict</th><th>Final action</th><th>By</th></tr>
              </thead>
              <tbody>
                {q.data.items.map((r) => (
                  <tr key={r.run_id} className="border-t border-slate-100 hover:bg-sky-50">
                    <td className="px-3 py-2"><Link className="font-medium text-sky-800 hover:underline" to={`/runs/${r.run_id}`}>{r.run_id}</Link></td>
                    <td><Link className="hover:underline" to={`/claims/${r.claim_id}`}>{r.claim_id}</Link></td>
                    <td><StatusBadge status={r.status} /></td>
                    <td className="tabular-nums">{dateTime(r.started_at)}</td>
                    <td className="tabular-nums">{duration(r)}</td>
                    <td>{r.verdict ? <><RiskBadge band={cap(r.verdict.risk)} /> <span className="text-slate-600">{ACTION_LABEL[r.verdict.recommended_action]}</span></> : '—'}</td>
                    <td>{r.verdict?.final_action ? ACTION_LABEL[r.verdict.final_action] ?? r.verdict.final_action : '—'}</td>
                    <td>{r.started_by}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={page} pageSize={PAGE} total={q.data.total} onPage={(p) => set('page', String(p))} />
        </>
      )}
      <SentReports />
    </div>
  )
}
