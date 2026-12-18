import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api'
import type { RunDetail } from '../lib/types'
import RunView from '../components/RunView'
import { RunTrace } from '../components/RunTrace'
import { Card, ErrorBox, PageHeader, Spinner } from '../components/ui'
import { IconArrowLeft } from '../components/icons'

export default function RunDetailPage() {
  const { runId = '' } = useParams()
  const d = useQuery({ queryKey: ['run-trace', runId], queryFn: () => api<RunDetail>(`/runs/${runId}`) })
  const claimId = d.data?.claim_id
  const header = (
    <PageHeader
      eyebrow={<Link to="/runs" className="link inline-flex items-center gap-1"><IconArrowLeft className="h-4 w-4" />Agent runs</Link>}
      title={<>Run {runId}{claimId && <>{' '}<span className="text-base font-normal text-hero-muted">on <Link className="link" to={`/claims/${claimId}`}>{claimId}</Link></span></>}</>}
      description="The agent's steps as they happened, its verdict, the person's decision and the case report." />
  )
  if (d.isPending) return <div className="space-y-6">{header}<Spinner /></div>
  if (d.isError) {
    const nf = (d.error as { status?: number }).status === 404
    return (
      <div className="space-y-6">
        {header}
        {nf ? <p className="rounded-xl border border-slate-200 bg-white p-6">Run <strong>{runId}</strong> was not found.</p> : <ErrorBox error={d.error} retry={() => d.refetch()} />}
      </div>
    )
  }
  return (
    <div className="space-y-6">
      {header}
      <Card title="Progress, verdict and decision"><RunView key={runId} runId={runId} onChange={() => void d.refetch()} reportOpen /></Card>
      <Card title="Node-by-node trace" bodyClassName="p-0"><RunTrace steps={d.data.steps} /></Card>
    </div>
  )
}
