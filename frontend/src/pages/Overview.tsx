import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../lib/api'
import { chartColors, useTheme } from '../lib/themeContext'
import { num, pct, rupeesShort } from '../lib/format'
import type { ModelMetrics, Overview as OverviewData } from '../lib/types'
import { Card, ErrorBox, Spinner, Stat } from '../components/ui'

// Two series, two clearly different colours (blue / orange), also distinguished by chart type.

export default function Overview() {
  const { theme } = useTheme()
  const C = chartColors(theme)
  const q = useQuery({ queryKey: ['overview'], queryFn: () => api<OverviewData>('/overview') })
  const m = useQuery({ queryKey: ['model-metrics'], queryFn: () => api<ModelMetrics>('/model/metrics') })
  if (q.isPending) return <Spinner />
  if (q.isError) return <ErrorBox error={q.error} retry={() => q.refetch()} />
  const { kpis, by_hospital, by_procedure, monthly, settings } = q.data
  const hospitals = [...by_hospital].sort((a, b) => b.flag_rate - a.flag_rate)
  const procedures = [...by_procedure].sort((a, b) => b.flag_rate - a.flag_rate).slice(0, 8)

  return (
    <div className="space-y-5">
      <h1 className="text-xl font-semibold">Overview</h1>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Claims" value={num(kpis.total_claims)} hint={`${num(kpis.health_claims)} health, ${num(kpis.scored_claims)} scored`} />
        <Stat label="High risk" value={<Link className="hover:underline" to="/claims?risk=High">{num(kpis.flagged)}</Link>}
          hint={`${pct(kpis.fraud_review_rate)} of scored claims`} />
        <Stat label="Open alerts" value={num(kpis.open_alerts)} />
        <Stat label="Total claimed" value={rupeesShort(kpis.total_claimed)} />
      </div>
      <p className="text-xs text-slate-500">
        High = hybrid score ≥ {settings.risk_high_hybrid.toFixed(1)}, Medium ≥ {settings.risk_medium_hybrid.toFixed(1)} (score = {Math.round(settings.hybrid_ml_weight * 100)}% ML percentile{settings.hybrid_ml_weight < 1 ? ` + ${Math.round((1 - settings.hybrid_ml_weight) * 100)}% rule score` : '; the rule score is shown as an explanation, not added'}). Cut-offs come from validation data only (High = cost-optimal, Medium = the level where High + Medium catch 60% of validation frauds) and are editable settings. <Link className="underline" to="/model">Model monitor</Link>
      </p>

      <Card title="Claims and high-risk claims per month">
        <div className="h-64" role="img" aria-label="Claims per month as bars and high-risk claims as a line">
          <ResponsiveContainer>
            <ComposedChart data={monthly} margin={{ left: 0, right: 8, top: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={C.grid} />
              <XAxis dataKey="month" tick={{ fontSize: 11, fill: C.axis }} />
              <YAxis yAxisId="l" tick={{ fontSize: 11, fill: C.axis }} />
              <YAxis yAxisId="r" orientation="right" tick={{ fontSize: 11, fill: C.axis }} />
              <Tooltip contentStyle={{ background: C.tipBg, borderColor: C.tipBorder, color: C.tipText }} />
              <Legend />
              <Bar yAxisId="l" dataKey="health_claims" name="Health claims" fill={C.blue} fillOpacity={0.7} />
              <Line yAxisId="r" dataKey="flagged" name="High risk" stroke={C.orange} strokeWidth={2} dot={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="High-risk rate by hospital">
          <RateBars rows={hospitals.map((h) => ({ key: h.hospital_id, name: `${h.hospital_id}${h.on_watchlist ? ' ⚑' : ''}`, rate: h.flag_rate, n: h.claims, link: `/claims?risk=High&hospital=${h.hospital_id}` }))} />
          <p className="mt-2 text-xs text-slate-500">⚑ = on the fraud watchlist. Click a bar's label to open the filtered queue.</p>
        </Card>
        <Card title="High-risk rate by procedure (top 8)">
          <RateBars rows={procedures.map((p) => ({ key: p.procedure_code, name: p.procedure_desc, rate: p.flag_rate, n: p.claims, link: `/claims?risk=High&procedure=${p.procedure_code}` }))} />
        </Card>
      </div>

      {m.data && <ModelSummary m={m.data} />}
    </div>
  )
}

function RateBars({ rows }: { rows: { key: string; name: string; rate: number; n: number; link: string }[] }) {
  const max = Math.max(...rows.map((r) => r.rate), 0.01)
  return (
    <ul className="space-y-1.5">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[9rem_1fr_6rem] items-center gap-2 text-sm">
          <Link to={r.link} className="truncate hover:underline" title={r.name}>{r.name}</Link>
          <div className="h-3 rounded bg-slate-100">
            <div className="h-3 rounded bg-orange-500" style={{ width: `${(r.rate / max) * 100}%` }} />
          </div>
          <span className="text-right tabular-nums text-slate-600">{pct(r.rate)} <span className="text-slate-500">of {num(r.n)}</span></span>
        </li>
      ))}
    </ul>
  )
}

function ModelSummary({ m }: { m: ModelMetrics }) {
  const c = m.comparison
  const rows: [string, Record<string, number>, 'main' | 'baseline'][] = [
    ['Main: XGBoost, extended features', c.main_extended_xgboost, 'main'],
    ['Baseline: XGBoost, base features', c.baseline_base_xgboost, 'baseline'],
    ['Main risk score (hybrid)', c.main_hybrid, 'main'],
    ['Baseline hybrid', c.baseline_hybrid, 'baseline'],
  ]
  return (
    <Card title="Model comparison on the holdout (cut-offs chosen on validation data only)">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase text-slate-500">
              <th className="py-1 pr-4">Model</th><th className="pr-4">PR-AUC</th><th className="pr-4">Recall in top 5%</th><th className="pr-4">ROC-AUC</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, d, who], i) => (
              <tr key={name} className="border-t border-slate-100">
                <td className="py-1 pr-4">{name}</td>
                <Cell v={d.pr_auc} win={i < 2 && c.winner.pr_auc === who} d={3} />
                <Cell v={d.recall_at_top5pct} win={i < 2 && c.winner.recall_at_top5pct === who} pct />
                <Cell v={d.roc_auc} d={3} win={i < 2 && c.winner.roc_auc === who} />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-500">{c.caveat} Risk bands use the hybrid score.</p>
    </Card>
  )
}

function Cell({ v, win, d = 3, pct: asPct }: { v: number; win?: boolean; d?: number; pct?: boolean }) {
  return (
    <td className={`pr-4 tabular-nums ${win ? 'font-semibold text-emerald-700' : ''}`}>
      {asPct ? pct(v) : v.toFixed(d)}{win ? ' ✓' : ''}
    </td>
  )
}

