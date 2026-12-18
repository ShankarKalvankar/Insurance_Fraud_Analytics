import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { num, rupees } from '../lib/format'
import type { LiveClaim } from '../lib/types'
import RunView, { StatusBadge } from '../components/RunView'
import { useToast } from '../components/toastContext'
import { Card, Empty, ErrorBox, PageHeader, RiskBadge, Spinner } from '../components/ui'

export default function Live() {
  const qc = useQueryClient()
  const toast = useToast()
  const [active, setActive] = useState<{ runId: string; claimId: string } | null>(null)
  const q = useQuery({ queryKey: ['live'], queryFn: () => api<{ items: LiveClaim[]; next_to_replay: string | null }>('/live/claims') })
  const refresh = () => void qc.invalidateQueries({ queryKey: ['live'] })
  const replay = useMutation({
    mutationFn: (claimId?: string) => api<{ run_id: string; claim_id: string }>(`/claims/live/replay${claimId ? `?claim_id=${encodeURIComponent(claimId)}` : ''}`, { method: 'POST' }),
    onSuccess: (r) => {
      setActive({ runId: r.run_id, claimId: r.claim_id })
      toast('ok', `Replaying ${r.claim_id}`)
      refresh()
    },
    onError: (e) => toast('error', e instanceof Error ? e.message : 'Could not start the replay'),
  })

  return (
    <div className="space-y-6">
      <PageHeader title={<span className="inline-flex items-center gap-3">Live claims <span aria-hidden="true" className="live-dot" /></span>}
        description="The 24 claims that arrived after the warehouse load. Replay one to score it and run the agent in real time."
        actions={
          <button onClick={() => replay.mutate(undefined)} disabled={replay.isPending || !q.data?.next_to_replay} className="btn btn-primary">
            {replay.isPending && <span aria-hidden="true" className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />}
            {q.data?.next_to_replay ? `Replay next (${q.data.next_to_replay})` : 'All replayed'}
          </button>
        } />
      {q.isPending && <Spinner />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty title="No live arrivals found.">The live.tpa_claims_raw table is empty. Run the ingest step (make data).</Empty>}
      {q.data && q.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr><th>Claim</th><th>Submitted</th><th>Hospital</th><th>Procedure</th><th className="text-right">Amount</th><th className="text-right">Hybrid</th><th>Risk</th><th>Agent run</th><th /></tr>
            </thead>
            <tbody>
              {q.data.items.map((c) => (
                <tr key={c.claim_id} className={active?.claimId === c.claim_id ? 'bg-blue-50 shadow-[inset_3px_0_0_var(--color-brand-600)]' : ''}>
                  <td><Link className="link" to={`/claims/${c.claim_id}`}>{c.claim_id}</Link></td>
                  <td className="text-slate-600 tabular-nums">{c.submitted_on}</td>
                  <td>{c.hospital_id}</td>
                  <td className="max-w-[10rem] truncate">{c.procedure_code}</td>
                  <td className="text-right tabular-nums">{rupees(c.claim_amount)}</td>
                  <td className="text-right tabular-nums">{num(c.hybrid_score, 1)}</td>
                  <td><RiskBadge band={c.risk_band} /></td>
                  <td>{c.run_status ? <StatusBadge status={c.run_status} /> : <span className="text-xs text-slate-500">Not replayed</span>}</td>
                  <td className="space-x-1 text-right whitespace-nowrap">
                    {c.run_id && <button onClick={() => setActive({ runId: c.run_id!, claimId: c.claim_id })} className="btn btn-ghost btn-sm text-blue-700">View run</button>}
                    <button onClick={() => replay.mutate(c.claim_id)} disabled={replay.isPending || c.run_status === 'running' || c.run_status === 'waiting_for_approval'}
                      className="btn btn-secondary btn-sm">{c.run_id ? 'Replay again' : 'Replay'}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {active && (
        <Card title={`Live run for ${active.claimId}`} className="animate-fade-up">
          <RunView key={active.runId} runId={active.runId} onChange={refresh} />
        </Card>
      )}
    </div>
  )
}
