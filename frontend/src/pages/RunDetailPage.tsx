import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api'
import type { RunDetail } from '../lib/types'
import RunView from '../components/RunView'
import { RunTrace } from '../components/RunTrace'
import { Card, ErrorBox, Spinner } from '../components/ui'

export default function RunDetailPage() {
  const { runId = '' } = useParams()
  const d = useQuery({ queryKey: ['run-trace', runId], queryFn: () => api<RunDetail>(`/runs/${runId}`) })
  if (d.isPending) return <Spinner />
  if (d.isError) {
    const nf = (d.error as { status?: number }).status === 404
    return (
      <div className="space-y-3">
        <Link to="/runs" className="text-sm text-sky-700 hover:underline">← Agent runs</Link>
        {nf ? <p className="rounded border border-slate-200 bg-white p-6">Run <strong>{runId}</strong> was not found.</p> : <ErrorBox error={d.error} retry={() => d.refetch()} />}
      </div>
    )
  }
  return (
    <div className="space-y-4">
      <Link to="/runs" className="text-sm text-sky-700 hover:underline">← Agent runs</Link>
      <h1 className="text-xl font-semibold">Run {runId} <span className="text-base font-normal text-slate-500">on <Link className="text-sky-800 hover:underline" to={`/claims/${d.data.claim_id}`}>{d.data.claim_id}</Link></span></h1>
      <Card title="Progress, verdict and decision"><RunView key={runId} runId={runId} onChange={() => void d.refetch()} reportOpen /></Card>
      <Card title="Node-by-node trace"><RunTrace steps={d.data.steps} /></Card>
    </div>
  )
}
