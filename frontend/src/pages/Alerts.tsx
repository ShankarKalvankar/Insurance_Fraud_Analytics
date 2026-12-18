import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api, qs } from '../lib/api'
import { dateTime } from '../lib/format'
import type { Alert } from '../lib/types'
import Pager from '../components/Pager'
import { useToast } from '../components/toastContext'
import { Empty, ErrorBox, PageHeader, RiskBadge, Spinner } from '../components/ui'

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
  const sel = 'field ml-2'
  return (
    <div className="space-y-6">
      <PageHeader title="Alerts" description="Rule alerts raised on claims. Acknowledge one once you have looked at it; every acknowledgement is audited."
        actions={
        <div className="flex flex-wrap gap-3 text-sm text-hero-muted">
          <label>Status <select aria-label="Status" value={status} onChange={(e) => set('status', e.target.value)} className={sel}>
            <option value="open">Open</option><option value="acknowledged">Acknowledged</option><option value="all">All</option></select></label>
          <label>Severity <select aria-label="Severity" value={severity} onChange={(e) => set('severity', e.target.value)} className={sel}>
            <option value="">All</option><option>High</option><option>Medium</option><option>Low</option></select></label>
        </div>} />
      {q.isPending && <Spinner />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty title="No alerts match.">Try another status filter.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <>
          <ul className="stagger divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200/80 bg-white shadow-card">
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
    <li className={`flex flex-wrap items-start gap-3 px-5 py-4 text-sm transition-colors hover:bg-slate-50/70 ${a.acknowledged ? '' : a.severity === 'High' ? 'shadow-[inset_3px_0_0_var(--color-red-500)]' : a.severity === 'Medium' ? 'shadow-[inset_3px_0_0_var(--color-amber-500)]' : ''}`}>
      <RiskBadge band={a.severity} />
      <div className="min-w-0 flex-1">
        <div className="font-medium text-slate-800">{a.message}</div>
        <div className="mt-0.5 text-xs text-slate-500">
          <span className="font-mono">{a.alert_id}</span> · {a.rule_id} · {dateTime(a.triggered_at)} · <Link className="link" to={`/claims/${a.claim_id}`}>{a.claim_id}</Link>
          {a.acknowledged && a.acknowledged_by && ` · acknowledged by ${a.acknowledged_by}`}
        </div>
      </div>
      {a.acknowledged ? (
        <span className="animate-pop rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200 ring-inset">✓ Acknowledged</span>
      ) : asking ? (
        <form className="animate-scale-in flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); ack.mutate() }}>
          <input aria-label="Comment (optional)" placeholder="Comment (optional)" value={comment} onChange={(e) => setComment(e.target.value)} className="field" />
          <button disabled={ack.isPending} className="btn btn-primary btn-sm px-3 py-1.5">{ack.isPending ? 'Saving…' : 'Confirm'}</button>
          <button type="button" onClick={() => setAsking(false)} className="btn btn-ghost btn-sm py-1.5">Cancel</button>
        </form>
      ) : (
        <button onClick={() => setAsking(true)} className="btn btn-secondary btn-sm px-3 py-1.5">Acknowledge</button>
      )}
    </li>
  )
}
