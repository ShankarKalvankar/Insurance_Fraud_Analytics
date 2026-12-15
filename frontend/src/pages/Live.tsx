import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { num, rupees } from '../lib/format'
import type { LiveClaim } from '../lib/types'
import RunView, { StatusBadge } from '../components/RunView'
import { useToast } from '../components/toastContext'
import { Card, Empty, ErrorBox, RiskBadge, Spinner } from '../components/ui'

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
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-semibold">Live claims</h1>
          <p className="text-sm text-slate-500">The 24 claims that arrived after the warehouse load. Replay one to score it and run the agent in real time.</p>
        </div>
        <button onClick={() => replay.mutate(undefined)} disabled={replay.isPending || !q.data?.next_to_replay}
          className="rounded bg-slate-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">
          {q.data?.next_to_replay ? `Replay next (${q.data.next_to_replay})` : 'All replayed'}
        </button>
      </div>
      {q.isPending && <Spinner />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <Empty title="No live arrivals found.">The live.tpa_claims_raw table is empty. Run the ingest step (make data).</Empty>}
      {q.data && q.data.items.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
              <tr><th className="px-3 py-2">Claim</th><th>Submitted</th><th>Hospital</th><th>Procedure</th><th className="text-right">Amount</th><th className="text-right">Hybrid</th><th>Risk</th><th>Agent run</th><th /></tr>
            </thead>
            <tbody>
              {q.data.items.map((c) => (
                <tr key={c.claim_id} className={`border-t border-slate-100 ${active?.claimId === c.claim_id ? 'bg-sky-50' : ''}`}>
                  <td className="px-3 py-1.5 font-medium"><Link className="text-sky-800 hover:underline" to={`/claims/${c.claim_id}`}>{c.claim_id}</Link></td>
                  <td className="tabular-nums">{c.submitted_on}</td>
                  <td>{c.hospital_id}</td>
                  <td className="max-w-[10rem] truncate">{c.procedure_code}</td>
                  <td className="text-right tabular-nums">{rupees(c.claim_amount)}</td>
                  <td className="text-right tabular-nums">{num(c.hybrid_score, 1)}</td>
                  <td><RiskBadge band={c.risk_band} /></td>
                  <td>{c.run_status ? <StatusBadge status={c.run_status} /> : <span className="text-slate-500">Not replayed</span>}</td>
                  <td className="space-x-2 whitespace-nowrap pr-3 text-right">
                    {c.run_id && <button onClick={() => setActive({ runId: c.run_id!, claimId: c.claim_id })} className="text-sky-800 hover:underline">View run</button>}
                    <button onClick={() => replay.mutate(c.claim_id)} disabled={replay.isPending || c.run_status === 'running' || c.run_status === 'waiting_for_approval'}
                      className="rounded border border-slate-300 bg-white px-2 py-0.5 hover:bg-slate-100 disabled:opacity-40">{c.run_id ? 'Replay again' : 'Replay'}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {active && (
        <Card title={`Live run for ${active.claimId}`}>
          <RunView key={active.runId} runId={active.runId} onChange={refresh} />
        </Card>
      )}
    </div>
  )
}
