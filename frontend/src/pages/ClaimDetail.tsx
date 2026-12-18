import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../lib/api'
import { dateTime, num, pct, rupees, shortDate } from '../lib/format'
import type { ClaimDetail as Detail, ClaimEvent, DocsResponse } from '../lib/types'
import AgentPanel from '../components/AgentPanel'
import DocumentViewer from '../components/DocumentViewer'
import { RuleFactors, ShapBars, Timeline } from '../components/Explain'
import { Badge, Card, ErrorBox, KV, RiskBadge, Spinner } from '../components/ui'
import { IconArrowLeft } from '../components/icons'

export default function ClaimDetail() {
  const { claimId = '' } = useParams()
  const id = encodeURIComponent(claimId)
  const d = useQuery({ queryKey: ['claim', claimId], queryFn: () => api<Detail>(`/claims/${id}`) })
  const ev = useQuery({ queryKey: ['claim-events', claimId], queryFn: () => api<ClaimEvent[]>(`/claims/${id}/events`) })
  const docs = useQuery({ queryKey: ['claim-docs', claimId], queryFn: () => api<DocsResponse>(`/claims/${id}/documents`) })

  if (d.isPending) return <Spinner />
  if (d.isError) {
    const notFound = (d.error as { status?: number }).status === 404
    return (
      <div className="space-y-3">
        <Link to="/claims" className="link inline-flex items-center gap-1 text-sm"><IconArrowLeft className="h-4 w-4" />Claims queue</Link>
        {notFound ? <p className="rounded-xl border border-slate-200 bg-white p-6">Claim <strong>{claimId}</strong> was not found.</p> : <ErrorBox error={d.error} retry={() => d.refetch()} />}
      </div>
    )
  }
  const { claim, policy, customer, hospital, scores, severity, cohort, procedure_norm: norm, alerts } = d.data
  const s = (v: unknown) => (v == null ? null : String(v))

  return (
    <div className="space-y-6">
      <Link to="/claims" className="link inline-flex items-center gap-1 text-sm"><IconArrowLeft className="h-4 w-4" />Claims queue</Link>
      <div className="space-y-2">
        <div className="eyebrow">Claim</div>
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{claimId}</h1>
          <RiskBadge band={scores?.risk_band} />
          {d.data.is_upload && <Badge tone="blue">Uploaded claim ({d.data.upload?.upload_id})</Badge>}
          {d.data.upload?.limited_data && <Badge tone="amber">⚠ Limited data</Badge>}
          {d.data.is_live_arrival && <Badge tone="blue">Live arrival, not yet in the warehouse</Badge>}
          <Badge>{s(claim.claim_status)}</Badge>
          {scores?.flagged && <span className="text-sm font-medium text-red-700">Flagged for review</span>}
        </div>
      </div>

      {d.data.upload?.limited_data && (
        <div role="note" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <p className="font-medium">⚠ Limited data: some inputs were not available, so documented defaults were used for this score.</p>
          <ul className="ml-4 mt-1 list-disc text-xs">{d.data.upload.limited_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        </div>
      )}

      <div className="stagger grid gap-6 lg:grid-cols-3">
        <Card title="Claim">
          <KV items={[
            ['Line of business', s(claim.lob)],
            ['Claim amount', rupees(claim.claim_amount as number)],
            ['Approved / paid', `${rupees(claim.approved_amount as number | null)} / ${rupees(claim.paid_amount as number | null)}`],
            ['Submitted', shortDate(s(claim.submission_date))],
            ['Admission → discharge', `${shortDate(s(claim.admission_date))} → ${shortDate(s(claim.discharge_date))}`],
            ['Procedure', s(claim.procedure_code)],
            ['Diagnosis', s(claim.diagnosis_code)],
            ['Treating doctor', s(claim.treating_doctor)],
            ['Source', s(claim.source_system)],
          ]} />
        </Card>
        <Card title="Policy, customer and hospital">
          <KV items={[
            ['Policy', s(policy?.policy_number)],
            ['Product', s(policy?.product_name)],
            ['Sum insured', rupees(policy?.sum_insured as number | undefined)],
            ['Policy period', `${shortDate(s(policy?.period_start))} → ${shortDate(s(policy?.period_end))}`],
            ['Customer', s(customer?.full_name)],
            ['KYC verified', customer ? (customer.kyc_verified ? 'Yes' : 'No') : null],
            ['Hospital', hospital ? `${s(hospital.hospital_name)} (${s(hospital.hospital_id)}), ${s(hospital.city)}` : null],
            ['Watchlist', hospital ? (hospital.fraud_watchlist ? `Yes: ${s(hospital.watchlist_reason)}` : 'No') : null],
          ]} />
        </Card>
        <Card title="Scores">
          {scores ? (
            <>
              <KV items={[
                ['Hybrid score', <strong key="h">{num(scores.hybrid_score, 1)} / 100</strong>],
                ['Rule score', `${num(scores.rule_score)} (${scores.rule_band})`],
                ['ML probability', `${scores.ml_prob?.toFixed(3)} (${num(scores.ml_percentile, 1)}th percentile)`],
                ['Anomaly score', scores.isolation_score?.toFixed(3) ?? null],
                ['Expected cost (norm)', norm ? `${rupees(norm.norm_amount)}, ${norm.typical_los_days} days` : null],
                ['Severity estimate', severity ? `${rupees(severity.severity_estimate)} (${rupees(severity.severity_low_p10)} – ${rupees(severity.severity_high_p90)})` : null],
                ['Claim vs estimate', severity ? `${severity.actual_vs_estimate.toFixed(2)}x` : null],
                ['Cohort position', cohort ? `${num(cohort.percentile_in_cohort, 1)}th percentile of ${num(cohort.cohort_size)} similar claims` : null],
              ]} />
              <p className="mt-2 text-xs text-slate-500">Model {scores.model_version}, scored {dateTime(scores.scored_at)}</p>
            </>
          ) : <p className="text-sm text-slate-500">This claim is not scored. Only health claims have fraud scores.</p>}
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card title="Rule factors"><RuleFactors factors={d.data.rule_factors} /></Card>
        <Card title="SHAP reasons (top drivers of the ML score)">
          <ShapBars reasons={d.data.shap_reasons} />
          <p className="mt-2 text-xs text-slate-500">XGBoost TreeSHAP contributions in log-odds. Orange pushes the risk up, blue pushes it down.</p>
        </Card>
        <Card title="Timeline">
          {ev.isPending ? <Spinner /> : ev.isError ? <ErrorBox error={ev.error} /> : <Timeline events={ev.data} />}
        </Card>
      </div>

      {alerts.length > 0 && (
        <Card title="Alerts">
          <ul className="space-y-2 text-sm">
            {alerts.map((a) => (
              <li key={a.alert_id} className="flex flex-wrap items-center gap-2"><RiskBadge band={a.severity} /> <span className="text-slate-800">{a.message}</span> <span className="text-xs text-slate-500">· {a.acknowledged ? 'acknowledged' : 'open'}</span></li>
            ))}
          </ul>
        </Card>
      )}

      <AgentPanel claimId={claimId} whyLow={d.data.why_low} />

      <Card title="Documents and OCR checks">
        {docs.isPending ? <Spinner /> : docs.isError ? <ErrorBox error={docs.error} retry={() => docs.refetch()} /> : <DocumentViewer data={docs.data} />}
      </Card>
      <p className="text-xs text-slate-500">ML probability {scores ? pct(scores.ml_prob, 1) : ''} is a calibrated model score on synthetic data, not a verdict.</p>
    </div>
  )
}
