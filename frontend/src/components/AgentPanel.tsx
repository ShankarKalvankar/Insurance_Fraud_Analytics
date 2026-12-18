import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../lib/api'
import type { Paged, Run } from '../lib/types'
import RunView from './RunView'
import { useToast } from './toastContext'
import { IconSparkle } from './icons'
import { Card, ErrorBox, Spinner } from './ui'

/** The agent panel on the claim page: Investigate button, live progress, verdict, report, decision. */
/** `whyLow` (non-empty for a Low-band claim): the claim is not sent for investigation and the reasons are shown instead. */
export default function AgentPanel({ claimId, whyLow }: { claimId: string; whyLow?: string[] }) {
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
  const low = !!whyLow?.length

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
      subtitle="Gathers the facts, checks documents and drafts the report. A person decides."
      right={low ? <span className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200 ring-inset">Low band: not investigated</span> : (
        <button onClick={investigate} disabled={active || latest.isPending} className="btn btn-primary">
          {busy ? <span aria-hidden="true" className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" /> : <IconSparkle className="h-4 w-4" />}
          {runId ? 'Investigate again' : 'Investigate'}
        </button>
      )}
    >
      {latest.isPending && <Spinner />}
      {latest.isError && <ErrorBox error={latest.error} retry={() => latest.refetch()} />}
      {low && (
        <div className="mb-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-950" data-testid="why-low">
          <p className="font-medium">This claim is in the Low band, so it is not sent for investigation. Why it is Low:</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 marker:text-emerald-500">{whyLow!.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      {!low && !latest.isPending && !runId && (
        <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-4 text-sm text-slate-500">No investigation yet. The agent scores the claim, looks up context, checks the documents, proposes a verdict and, for high risk, waits for your decision.</div>
      )}
      {runId && <RunView key={runId} runId={runId} onChange={refresh} />}
    </Card>
  )
}
