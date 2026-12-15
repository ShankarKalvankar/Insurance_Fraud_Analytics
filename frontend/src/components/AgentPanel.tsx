import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../lib/api'
import type { Paged, Run } from '../lib/types'
import RunView from './RunView'
import { useToast } from './toastContext'
import { Card, ErrorBox, Spinner } from './ui'

/** The agent panel on the claim page: Investigate button, live progress, verdict, report, decision. */
export default function AgentPanel({ claimId }: { claimId: string }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [started, setStarted] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const latest = useQuery({
    queryKey: ['claim-runs', claimId],
    queryFn: () => api<Paged<Run>>(`/runs?claim_id=${encodeURIComponent(claimId)}&page_size=1`),
  })
  const runId = started ?? latest.data?.items[0]?.run_id ?? null
  const status = latest.data?.items[0]?.status
  const active = busy || status === 'running' || status === 'waiting_for_approval'

  async function investigate() {
    setBusy(true)
    try {
      const r = await api<{ run_id: string }>(`/claims/${encodeURIComponent(claimId)}/investigate`, { method: 'POST' })
      setStarted(r.run_id)
      await qc.invalidateQueries({ queryKey: ['claim-runs', claimId] })
    } catch (e) {
      toast('error', e instanceof Error ? e.message : 'Could not start the investigation')
    } finally {
      setBusy(false)
    }
  }

  // a run changed: refresh what depends on it (timeline, upload counts and status columns)
  const refresh = () => {
    for (const k of ['claim-runs', 'claim-events', 'claim-summary']) void qc.invalidateQueries({ queryKey: [k, claimId] })
    for (const k of ['uploads', 'upload-claims']) void qc.invalidateQueries({ queryKey: [k] })
  }

  return (
    <Card
      title="Investigation agent"
      right={
        <button onClick={investigate} disabled={active || latest.isPending}
          className="rounded bg-slate-900 px-3 py-1 text-sm font-medium text-white disabled:opacity-50">
          {runId ? 'Investigate again' : 'Investigate'}
        </button>
      }
    >
      {latest.isPending && <Spinner />}
      {latest.isError && <ErrorBox error={latest.error} retry={() => latest.refetch()} />}
      {!latest.isPending && !runId && (
        <p className="text-sm text-slate-500">No investigation yet. The agent scores the claim, looks up context, checks the documents, proposes a verdict and, for high risk, waits for your decision.</p>
      )}
      {runId && <RunView key={runId} runId={runId} onChange={refresh} />}
    </Card>
  )
}
