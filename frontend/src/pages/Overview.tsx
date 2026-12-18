import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../lib/api'
import { chartColors, tipStyle, useTheme } from '../lib/themeContext'
import { num, pct, rupeesShort } from '../lib/format'
import type { ModelMetrics, Overview as OverviewData } from '../lib/types'
import { IconBell, IconClaims, IconCoins, IconInfo, IconWarning } from '../components/icons'
import { Card, ErrorBox, PageHeader, Spinner, Stat, TableView } from '../components/ui'

const compact = (v: number) => (v >= 10_000 ? `${Math.round(v / 1000)}K` : v.toLocaleString('en-IN'))

export default function Overview() {
  const { theme } = useTheme()
  const C = chartColors(theme)
  const q = useQuery({ queryKey: ['overview'], queryFn: () => api<OverviewData>('/overview') })
  const m = useQuery({ queryKey: ['model-metrics'], queryFn: () => api<ModelMetrics>('/model/metrics') })
  const header = <PageHeader title="Overview" description="Portfolio risk at a glance: how many claims came in, how many are High risk, and where they come from." />
  if (q.isPending) return <div className="space-y-6">{header}<Spinner /></div>
  if (q.isError) return <div className="space-y-6">{header}<ErrorBox error={q.error} retry={() => q.refetch()} /></div>
  const { kpis, by_hospital, by_procedure, monthly, settings } = q.data
  const hospitals = [...by_hospital].sort((a, b) => b.flag_rate - a.flag_rate)
  const procedures = [...by_procedure].sort((a, b) => b.flag_rate - a.flag_rate).slice(0, 8)
  const axis = { tick: { fontSize: 11, fill: C.axis }, tickLine: false, axisLine: { stroke: C.baseline } }

  // One measure per chart: claim volume and high-risk counts have different scales, so they are not put on two y-axes.
  const monthChart = (key: 'health_claims' | 'flagged', name: string, kind: 'bar' | 'area') => (
    <div className="h-60" role="img" aria-label={`${name} per month`}>
      <ResponsiveContainer>
        {kind === 'bar' ? (
          <BarChart data={monthly} margin={{ left: -8, right: 4, top: 8 }}>
            <CartesianGrid vertical={false} stroke={C.grid} />
            <XAxis dataKey="month" {...axis} minTickGap={16} />
            <YAxis {...axis} axisLine={false} width={48} tickFormatter={compact} />
            <Tooltip contentStyle={tipStyle(C)} cursor={{ fill: C.grid, opacity: 0.6 }} formatter={(v) => [num(Number(v)), name]} />
            <Bar dataKey={key} name={name} fill={C.blue} maxBarSize={24} radius={[4, 4, 0, 0]} animationDuration={700} />
          </BarChart>
        ) : (
          <AreaChart data={monthly} margin={{ left: -8, right: 4, top: 8 }}>
            <CartesianGrid vertical={false} stroke={C.grid} />
            <XAxis dataKey="month" {...axis} minTickGap={16} />
            <YAxis {...axis} axisLine={false} width={48} tickFormatter={compact} allowDecimals={false} />
            <Tooltip contentStyle={tipStyle(C)} cursor={{ stroke: C.baseline }} formatter={(v) => [num(Number(v)), name]} />
            <Area dataKey={key} name={name} stroke={C.blue} strokeWidth={2} fill={C.blue} fillOpacity={0.1}
              dot={false} activeDot={{ r: 4, stroke: C.surface, strokeWidth: 2 }} animationDuration={900} />
          </AreaChart>
        )}
      </ResponsiveContainer>
    </div>
  )

  return (
    <div className="space-y-6">
      {header}

      <div className="stagger grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Claims" value={num(kpis.total_claims)} hint={`${num(kpis.health_claims)} health, ${num(kpis.scored_claims)} scored`}
          icon={<IconClaims className="h-[18px] w-[18px]" />} tone="blue" trend={monthly.map((x) => x.health_claims)} />
        <Stat label="High risk" value={num(kpis.flagged)} hint={`${pct(kpis.fraud_review_rate)} of scored claims · open the queue`} to="/claims?risk=High"
          icon={<IconWarning className="h-[18px] w-[18px]" />} tone="red" trend={monthly.map((x) => x.flagged)} />
        <Stat label="Open alerts" value={num(kpis.open_alerts)} hint="Waiting to be acknowledged" to="/alerts"
          icon={<IconBell className="h-[18px] w-[18px]" />} tone="amber" />
        <Stat label="Total claimed" value={rupeesShort(kpis.total_claimed)} hint="Across all claims in the warehouse"
          icon={<IconCoins className="h-[18px] w-[18px]" />} tone="emerald" />
      </div>

      <div className="flex gap-3 rounded-xl border border-blue-100 bg-blue-50/60 p-3.5 text-xs leading-relaxed text-slate-600">
        <IconInfo className="h-4 w-4 shrink-0 text-blue-600" />
        <p>
          High = hybrid score ≥ {settings.risk_high_hybrid.toFixed(1)}, Medium ≥ {settings.risk_medium_hybrid.toFixed(1)} (score = {Math.round(settings.hybrid_ml_weight * 100)}% ML percentile{settings.hybrid_ml_weight < 1 ? ` + ${Math.round((1 - settings.hybrid_ml_weight) * 100)}% rule score` : '; the rule score is shown as an explanation, not added'}). Cut-offs come from validation data only (High = cost-optimal, Medium = the level where High + Medium catch 60% of validation frauds) and are editable settings. <Link className="link" to="/model">Model monitor</Link>
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Health claims per month" subtitle="All health claims received">
          {monthChart('health_claims', 'Health claims', 'bar')}
          <TableView caption="Health claims per month" head={['Month', 'Health claims']} rows={monthly.map((x) => [x.month, num(x.health_claims)])} />
        </Card>
        <Card title="High-risk claims per month" subtitle="Claims in the High band">
          {monthChart('flagged', 'High-risk claims', 'area')}
          <TableView caption="High-risk claims per month" head={['Month', 'High-risk claims']} rows={monthly.map((x) => [x.month, num(x.flagged)])} />
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="High-risk rate by hospital" subtitle="⚑ = on the fraud watchlist. Click a name to open the filtered queue.">
          <RateBars caption="High-risk rate by hospital" rows={hospitals.map((h) => ({ key: h.hospital_id, name: `${h.hospital_id}${h.on_watchlist ? ' ⚑' : ''}`, rate: h.flag_rate, n: h.claims, link: `/claims?risk=High&hospital=${h.hospital_id}` }))} />
        </Card>
        <Card title="High-risk rate by procedure" subtitle="Top 8 procedures by rate">
          <RateBars caption="High-risk rate by procedure" rows={procedures.map((p) => ({ key: p.procedure_code, name: p.procedure_desc, rate: p.flag_rate, n: p.claims, link: `/claims?risk=High&procedure=${p.procedure_code}` }))} />
        </Card>
      </div>

      {m.data && <ModelSummary m={m.data} />}
    </div>
  )
}

/** One series: thin bars on a tinted track of the same hue, rounded at the data end, the rate as the only label. */
function RateBars({ rows, caption }: { rows: { key: string; name: string; rate: number; n: number; link: string }[]; caption: string }) {
  const max = Math.max(...rows.map((r) => r.rate), 0.01)
  return (
    <>
      <ul className="space-y-2.5">
        {rows.map((r, i) => (
          <li key={r.key} className="grid grid-cols-[9.5rem_1fr_3.5rem] items-center gap-3 text-sm" title={`${pct(r.rate)} of ${num(r.n)} claims`}>
            <Link to={r.link} className="truncate text-slate-700 transition-colors hover:text-blue-700 hover:underline" title={r.name}>{r.name}</Link>
            <div className="h-2.5 rounded-full bg-viz-1/12">
              <div className="animate-grow-x h-2.5 origin-left rounded-r-[4px] bg-viz-1" style={{ width: `${(r.rate / max) * 100}%`, animationDelay: `${i * 45}ms` }} />
            </div>
            <span className="text-right text-slate-700 tabular-nums">{pct(r.rate)}</span>
          </li>
        ))}
      </ul>
      <TableView caption={caption} head={['Name', 'High-risk rate', 'Claims']} rows={rows.map((r) => [r.name, pct(r.rate), num(r.n)])} />
    </>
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
    <Card title="Model comparison on the holdout" subtitle="Cut-offs chosen on validation data only" bodyClassName="p-0">
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr><th>Model</th><th className="text-right">PR-AUC</th><th className="text-right">Recall in top 5%</th><th className="text-right">ROC-AUC</th></tr>
          </thead>
          <tbody>
            {rows.map(([name, d, who], i) => (
              <tr key={name}>
                <td className={who === 'main' ? 'font-medium text-slate-900' : 'text-slate-700'}>{name}</td>
                <Cell v={d.pr_auc} win={i < 2 && c.winner.pr_auc === who} d={3} />
                <Cell v={d.recall_at_top5pct} win={i < 2 && c.winner.recall_at_top5pct === who} pct />
                <Cell v={d.roc_auc} d={3} win={i < 2 && c.winner.roc_auc === who} />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">{c.caveat} Risk bands use the hybrid score.</p>
    </Card>
  )
}

function Cell({ v, win, d = 3, pct: asPct }: { v: number; win?: boolean; d?: number; pct?: boolean }) {
  return (
    <td className={`text-right tabular-nums ${win ? 'font-semibold text-emerald-700' : ''}`}>
      {asPct ? pct(v) : v.toFixed(d)}{win ? ' ✓' : ''}
    </td>
  )
}
