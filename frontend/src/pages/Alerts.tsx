import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api, qs } from '../lib/api'
import { dateTime } from '../lib/format'
import type { Alert } from '../lib/types'
import Pager from '../components/Pager'
import { useToast } from '../components/toastContext'
import { ErrorBox, RiskBadge, Spinner } from '../components/ui'

const PAGE = 50

export default function Alerts() {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? 'open'
  const severity = params.get('severity') ?? ''
  const page = Number(params.get('page') ?? 1)
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v)
    else p.delete(k)
    if (k !== 'page') p.delete('page')
    setParams(p, { replace: true })
  }
  const q = useQuery({
    queryKey: ['alerts', status, severity, page],
    queryFn: () => api<{ items: Alert[]; total: number; open: number }>(`/alerts${qs({ status, severity, page, page_size: PAGE })}`),
  })
  const sel = 'rounded border border-slate-300 bg-white px-2 py-1 text-sm'
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold">Alerts</h1>
        <div className="flex gap-3 text-sm">
          <label>Status <select aria-label="Status" value={status} onChange={(e) => set('status', e.target.value)} className={sel}>
            <option value="open">Open</option><option value="acknowledged">Acknowledged</option><option value="all">All</option></select></label>
          <label>Severity <select aria-label="Severity" value={severity} onChange={(e) => set('severity', e.target.value)} className={sel}>
            <option value="">All</option><option>High</option><option>Medium</option><option>Low</option></select></label>
        </div>
      </div>
      {q.isPending && <Spinner />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <p className="rounded border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">No alerts match.</p>}
      {q.data && q.data.items.length > 0 && (
        <>
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white shadow-sm">
            {q.data.items.map((a) => <AlertRow key={a.alert_id} a={a} />)}
          </ul>
          <Pager page={page} pageSize={PAGE} total={q.data.total} onPage={(p) => set('page', String(p))} />
        </>
      )}
    </div>
  )
}

function AlertRow({ a }: { a: Alert }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [asking, setAsking] = useState(false)
  const [comment, setComment] = useState('')
  const ack = useMutation({
    mutationFn: () => api(`/alerts/${a.alert_id}/ack`, { method: 'POST', body: JSON.stringify({ comment: comment.trim() || null }) }),
    onSuccess: () => {
      toast('ok', `Alert ${a.alert_id} acknowledged`)
      void qc.invalidateQueries({ queryKey: ['alerts'] })
      void qc.invalidateQueries({ queryKey: ['overview'] })
    },
    onError: (e) => toast('error', e instanceof Error ? e.message : 'Could not acknowledge'),
  })
  return (
    <li className="flex flex-wrap items-start gap-3 px-4 py-3 text-sm">
      <RiskBadge band={a.severity} />
      <div className="min-w-0 flex-1">
        <div>{a.message}</div>
        <div className="text-xs text-slate-500">
          {a.alert_id} · {a.rule_id} · {dateTime(a.triggered_at)} · <Link className="text-sky-800 hover:underline" to={`/claims/${a.claim_id}`}>{a.claim_id}</Link>
          {a.acknowledged && a.acknowledged_by && ` · acknowledged by ${a.acknowledged_by}`}
        </div>
      </div>
      {a.acknowledged ? (
        <span className="text-xs text-emerald-700">✓ Acknowledged</span>
      ) : asking ? (
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); ack.mutate() }}>
          <input aria-label="Comment (optional)" placeholder="Comment (optional)" value={comment} onChange={(e) => setComment(e.target.value)} className="rounded border border-slate-300 px-2 py-1" />
          <button disabled={ack.isPending} className="rounded bg-slate-900 px-3 py-1 text-white disabled:opacity-50">{ack.isPending ? 'Saving…' : 'Confirm'}</button>
          <button type="button" onClick={() => setAsking(false)} className="text-slate-600 hover:underline">Cancel</button>
        </form>
      ) : (
        <button onClick={() => setAsking(true)} className="rounded border border-slate-300 bg-white px-3 py-1 hover:bg-slate-100">Acknowledge</button>
      )}
    </li>
  )
}
