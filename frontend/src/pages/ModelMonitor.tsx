import { useQuery } from '@tanstack/react-query'
import { useMemo, useState, type ReactNode } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Card, Empty, ErrorBox, GlassStatSkeletons, GlassTiles, PageHeader, Segmented, Spinner, Stat, TableView } from '../components/ui'
import { api } from '../lib/api'
import { dateTime, num, pct, rupeesShort } from '../lib/format'
import { chartColors, tipStyle, useTheme } from '../lib/themeContext'
import type { ModelEval, ModelMetricsFull, Sweep } from '../lib/types'

type Dataset = 'holdout_live_health' | 'validation_time_split'

/** key in metrics.json -> display name, role */
const MODELS: { key: string; name: string; role: 'MAIN' | 'BASELINE' | 'OTHER' }[] = [
  { key: 'xgboost_extended', name: 'XGBoost, extended features', role: 'MAIN' },
  { key: 'hybrid_extended', name: 'Risk score used for bands (hybrid)', role: 'MAIN' },
  { key: 'xgboost', name: 'XGBoost, base features', role: 'BASELINE' },
  { key: 'hybrid', name: 'Hybrid, base XGBoost (70% ML + 30% rules)', role: 'BASELINE' },
  { key: 'rules', name: 'Rules only', role: 'OTHER' },
  { key: 'logreg', name: 'Logistic regression', role: 'OTHER' },
  { key: 'random_forest', name: 'Random forest', role: 'OTHER' },
  { key: 'isolation_forest', name: 'Isolation Forest (unsupervised)', role: 'OTHER' },
]

// Curves differ by colour AND dash pattern, so they can be told apart without colour vision. Series 1-3 are the
// validated chart colours; "Rules only" is a reference, drawn in the quiet secondary ink.
const CURVES = [
  { key: 'xgboost_extended', name: 'Main XGBoost (extended)', color: 'blue', dash: undefined, width: 2.5 },
  { key: 'xgboost', name: 'Baseline XGBoost (base)', color: 'orange', dash: '8 4', width: 2 },
  { key: 'hybrid', name: 'Baseline hybrid', color: 'teal', dash: '2 3', width: 2 },
  { key: 'rules', name: 'Rules only', color: 'grey', dash: '10 3 2 3', width: 2 },
] as const

export default function ModelMonitor() {
  const m = useQuery({ queryKey: ['model-metrics-curves'], queryFn: () => api<ModelMetricsFull>('/model/metrics?curves=true') })
  const [dataset, setDataset] = useState<Dataset>('holdout_live_health')
  // the four headline numbers sit on the dark band as glass tiles, under the title
  const header = (actions?: ReactNode, tiles?: ReactNode) => (
    <PageHeader title="Model monitor" description="How well the risk score ranks frauds, which signals it relies on, and what a different cut-off would do."
      actions={actions} overlap={false}>
      {tiles}
    </PageHeader>
  )
  if (m.isPending) return <div className="space-y-6">{header(undefined, <GlassStatSkeletons />)}<Spinner tiles={false} text="Loading model metrics…" /></div>
  if (m.isError) {
    const none = (m.error as { status?: number }).status === 404
    return (
      <div className="space-y-6">
        {header()}
        {none
          ? <Empty title="No trained model yet.">Run <code>python backend/scripts/train_models.py</code>, then <code>score_all.py</code>.</Empty>
          : <ErrorBox error={m.error} retry={() => m.refetch()} />}
      </div>
    )
  }
  const d = m.data
  const ev = d[dataset]
  return (
    <div className="space-y-6">
      {header(
        <Segmented label="Dataset" value={dataset} onChange={setDataset}
          options={[['holdout_live_health', 'Holdout (9,347 claims, answer key)'], ['validation_time_split', 'Validation (time split)']] as const} />,
        <GlassTiles>
          <Stat glass label="Main model" value={<span className="text-base">{d.model_version}</span>} hint={`trained ${dateTime(d.trained_at)} · seed ${d.seed}`} />
          <Stat glass label="ML share of the risk score" value={`${Math.round(d.extended_model.hybrid_ml_weight * 100)}%`} hint="chosen on validation data" />
          <Stat glass label="High cut-off" value={d.thresholds.hybrid.toFixed(1)} hint="cost-optimal on validation" />
          <Stat glass label="Medium cut-off" value={d.thresholds.medium_hybrid.toFixed(1)} hint={`High + Medium catch ${pct(d.settings.medium_target_recall, 0)} of validation frauds`} />
        </GlassTiles>,
      )}

      <Comparison ev={ev} d={d} dataset={dataset} />
      <Curves ev={ev} dataset={dataset} />
      <div className="grid gap-6 lg:grid-cols-2">
        <Importance d={d} />
        <WeightGrid d={d} />
      </div>
      <ThresholdExplorer high={d.thresholds.hybrid} medium={d.thresholds.medium_hybrid} />
      <p className="text-xs text-slate-500">{d.threshold_policy}.</p>
    </div>
  )
}

function Comparison({ ev, d, dataset }: { ev: Record<string, ModelEval>; d: ModelMetricsFull; dataset: Dataset }) {
  const rows = MODELS.filter((x) => ev[x.key])
  const best = (k: 'roc_auc' | 'pr_auc' | 'recall_at_top5pct') => Math.max(...rows.map((r) => ev[r.key][k]))
  const bests = { roc_auc: best('roc_auc'), pr_auc: best('pr_auc'), recall_at_top5pct: best('recall_at_top5pct') }
  const first = ev.xgboost_extended
  return (
    <Card title={`Metrics comparison, ${dataset === 'holdout_live_health' ? 'holdout' : 'validation'}`} subtitle={`${num(first.n)} claims, ${first.n_fraud} frauds`} bodyClassName="p-0">
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead>
            <tr>
              <th>Model</th><th>Role</th>
              <th className="text-right">ROC-AUC</th><th className="text-right">PR-AUC</th><th className="text-right">Recall in top 5%</th>
              <th className="text-right">Flagged</th><th className="text-right">Precision</th><th className="text-right">Recall</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const x = ev[r.key]
              return (
                <tr key={r.key} className={r.role === 'MAIN' ? 'bg-blue-50/40 font-medium' : ''}>
                  <td className="text-slate-900">{r.name}</td>
                  <td><RoleTag role={r.role} /></td>
                  <Num v={x.roc_auc} top={x.roc_auc === bests.roc_auc} />
                  <Num v={x.pr_auc} top={x.pr_auc === bests.pr_auc} />
                  <Num v={x.recall_at_top5pct} pct top={x.recall_at_top5pct === bests.recall_at_top5pct} />
                  <td className="text-right tabular-nums">{num(x.flagged)}</td>
                  <td className="text-right tabular-nums">{pct(x.precision)}</td>
                  <td className="text-right tabular-nums">{pct(x.recall)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
        ✓ marks the best value in each ranking column. Flagged, precision and recall use each model’s own cut-off, chosen on validation data.
        {dataset === 'validation_time_split' && ' On this tab the cut-offs were tuned on the same data, so those three columns are optimistic.'}
        {' '}The main model uses {Math.round(d.extended_model.hybrid_ml_weight * 100)}% ML, so its risk score ranks like the ML score alone (percentile steps can differ slightly in the third decimal).
      </p>
    </Card>
  )
}

function RoleTag({ role }: { role: string }) {
  const cls = role === 'MAIN' ? 'bg-blue-50 text-blue-700 ring-1 ring-blue-200 ring-inset' : role === 'BASELINE' ? 'bg-slate-100 text-slate-700 ring-1 ring-slate-200 ring-inset' : 'text-slate-500'
  return <span className={`rounded-md px-1.5 py-0.5 text-[10px] font-semibold tracking-wide uppercase ${cls}`}>{role === 'OTHER' ? 'reference' : role}</span>
}

function Num({ v, top, pct: asPct }: { v: number; top: boolean; pct?: boolean }) {
  return <td className={`text-right tabular-nums ${top ? 'font-semibold text-emerald-700' : ''}`}>{asPct ? pct(v) : v.toFixed(3)}{top ? ' ✓' : ''}</td>
}

function Curves({ ev, dataset }: { ev: Record<string, ModelEval>; dataset: Dataset }) {
  const { theme } = useTheme()
  const C = chartColors(theme)
  const [on, setOn] = useState<Record<string, boolean>>({ xgboost_extended: true, xgboost: true, hybrid: false, rules: true })
  const avail = CURVES.filter((c) => ev[c.key]?.pr_curve)
  if (avail.length === 0) return null
  const tip = tipStyle(C)
  const ax = { tick: { fontSize: 11, fill: C.axis }, tickLine: false, axisLine: { stroke: C.baseline } }
  const chart = (kind: 'pr_curve' | 'roc_curve', xl: string, yl: string, title: string) => (
    <div>
      <h3 className="mb-2 text-[13px] font-semibold text-slate-700">{title}</h3>
      <div className="h-72" role="img" aria-label={`${title} for the selected models`}>
        <ResponsiveContainer>
          <LineChart margin={{ left: 0, right: 12, top: 8, bottom: 14 }}>
            <CartesianGrid stroke={C.grid} />
            <XAxis type="number" dataKey="x" domain={[0, 1]} {...ax} label={{ value: xl, position: 'insideBottom', offset: -8, fontSize: 11, fill: C.axis }} />
            <YAxis type="number" domain={[0, 1]} {...ax} label={{ value: yl, angle: -90, position: 'insideLeft', fontSize: 11, fill: C.axis }} />
            <Tooltip contentStyle={tip} formatter={(v) => (typeof v === 'number' ? v.toFixed(3) : v)} labelFormatter={(l) => `${xl} ${Number(l).toFixed(3)}`} />
            <Legend wrapperStyle={{ fontSize: 11, paddingTop: 6 }} iconType="plainline" />
            {kind === 'roc_curve' && <Line data={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} dataKey="y" name="Chance" stroke={C.axis} strokeWidth={1.5} strokeDasharray="6 4" dot={false} isAnimationActive={false} legendType="plainline" />}
            {avail.filter((c) => on[c.key]).map((c) => (
              <Line key={c.key} data={(ev[c.key][kind] ?? []).map(([x, y]) => ({ x, y }))} dataKey="y" name={c.name}
                stroke={C[c.color]} strokeWidth={c.width} strokeDasharray={c.dash} strokeLinecap="round" dot={false} animationDuration={900} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
  return (
    <Card title={`Precision–recall and ROC curves, ${dataset === 'holdout_live_health' ? 'holdout' : 'validation'}`}
      right={
        <div className="flex flex-wrap gap-1.5 text-xs">
          {avail.map((c) => (
            <label key={c.key} className={`flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 transition-colors ${on[c.key] ? 'border-slate-300 bg-white text-slate-800 shadow-xs' : 'border-transparent bg-slate-100 text-slate-500'}`}>
              <input type="checkbox" className="sr-only" checked={!!on[c.key]} onChange={(e) => setOn({ ...on, [c.key]: e.target.checked })} />
              <svg width="16" height="6" aria-hidden="true"><line x1="1" y1="3" x2="15" y2="3" stroke={C[c.color]} strokeWidth={2.5} strokeDasharray={c.dash} strokeLinecap="round" opacity={on[c.key] ? 1 : 0.4} /></svg>
              {c.name}
            </label>
          ))}
        </div>
      }>
      <div className="grid gap-6 lg:grid-cols-2">
        {chart('pr_curve', 'Recall', 'Precision', 'Precision–recall')}
        {chart('roc_curve', 'False-positive rate', 'True-positive rate', 'ROC')}
      </div>
      <p className="mt-3 text-xs text-slate-500">Frauds are rare (about 2%), so the precision–recall curve is the more telling one: a random ranking sits at the base rate near the bottom.</p>
    </Card>
  )
}

function Importance({ d }: { d: ModelMetricsFull }) {
  const [which, setWhich] = useState<'main' | 'base'>('main')
  const rows = (which === 'main' ? d.feature_importance : d.feature_importance_base).slice(0, 12)
  const max = Math.max(...rows.map((r) => r.gain), 1e-9)
  return (
    <Card title="Feature importance" subtitle="XGBoost gain, top 12" right={
      <Segmented label="Model" size="sm" value={which} onChange={setWhich} options={[['main', 'Main'], ['base', 'Baseline']] as const} />}>
      <ul key={which} className="space-y-2.5">
        {rows.map((r, i) => (
          <li key={r.feature} className="grid grid-cols-[11rem_1fr_3.5rem] items-center gap-3 text-sm">
            <span className="truncate font-mono text-xs text-slate-700" title={r.feature}>{r.feature}</span>
            <div className="h-2.5 rounded-full bg-viz-1/12"><div className="animate-grow-x h-2.5 origin-left rounded-r-[4px] bg-viz-1" style={{ width: `${(r.gain / max) * 100}%`, animationDelay: `${i * 40}ms` }} /></div>
            <span className="text-right text-slate-700 tabular-nums">{r.gain.toFixed(0)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-slate-500">Gain shows what the model relies on, not cause and effect. severity_ratio was removed from the main model because it leaks the label.</p>
    </Card>
  )
}

function WeightGrid({ d }: { d: ModelMetricsFull }) {
  const g = d.extended_model.weight_grid
  const chosen = String(d.extended_model.hybrid_ml_weight)
  return (
    <Card title="ML weight in the risk score" subtitle="Chosen on validation data" bodyClassName="p-0">
      <div className="overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr>
            <th rowSpan={2}>ML weight</th><th colSpan={2} className="text-center">Validation</th><th colSpan={2} className="text-center">Holdout (reading only)</th>
          </tr>
          <tr><th className="text-right">PR-AUC</th><th className="text-right">R@5%</th><th className="text-right">PR-AUC</th><th className="text-right">R@5%</th></tr>
        </thead>
        <tbody>
          {Object.entries(g).map(([w, r]) => (
            <tr key={w} className={w === chosen ? 'bg-emerald-50/60 font-semibold' : ''}>
              <td>{Math.round(Number(w) * 100)}%{w === chosen ? ' ✓ chosen' : ''}</td>
              <td className="text-right tabular-nums">{r.validation.pr_auc.toFixed(3)}</td><td className="text-right tabular-nums">{pct(r.validation.recall_at_top5pct)}</td>
              <td className="text-right tabular-nums">{r.holdout.pr_auc.toFixed(3)}</td><td className="text-right tabular-nums">{pct(r.holdout.recall_at_top5pct)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      <p className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">{d.extended_model.weight_policy}. Every share of rule score lowered both ranking measures, so the rule score is kept as an explanation (rule factors on each claim) rather than added to the ranking.</p>
    </Card>
  )
}

/** Precision / recall / flagged count at any cut-off, on the holdout. One request; the slider then needs none. */
function ThresholdExplorer({ high, medium }: { high: number; medium: number }) {
  const { theme } = useTheme()
  const C = chartColors(theme)
  const q = useQuery({ queryKey: ['threshold-sweep'], queryFn: () => api<Sweep>('/model/threshold-sweep') })
  const [t, setT] = useState<number | null>(null)
  const cur = t ?? high
  const pt = useMemo(() => {
    if (!q.data) return null
    return q.data.points.reduce((a, b) => (Math.abs(b.t - cur) < Math.abs(a.t - cur) ? b : a))
  }, [q.data, cur])
  return (
    <Card title="Threshold explorer (holdout)">
      {q.isPending && <Spinner text="Loading the threshold sweep…" rows={3} />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && pt && (
        <div className="space-y-4">
          <div>
            <label htmlFor="thr" className="text-sm font-medium text-slate-800">Risk-score cut-off: <span className="ml-1 rounded-md bg-slate-100 px-1.5 py-0.5 tabular-nums">{cur.toFixed(1)}</span></label>
            <input id="thr" type="range" min={0} max={100} step={0.5} value={cur} onChange={(e) => setT(Number(e.target.value))}
              aria-valuetext={`cut-off ${cur.toFixed(1)}`} className="mt-3 w-full accent-brand-600" />
            <div className="mt-2 flex flex-wrap gap-2">
              <button onClick={() => setT(high)} className="btn btn-secondary btn-sm">▲ High cut-off ({high.toFixed(1)})</button>
              <button onClick={() => setT(medium)} className="btn btn-secondary btn-sm">◆ Medium cut-off ({medium.toFixed(1)})</button>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="sweep-stats">
            <Stat label="Flagged" value={num(pt.flagged)} hint={`${pct(pt.flagged / q.data.n)} of ${num(q.data.n)} claims`} />
            <Stat label="Precision" value={pt.precision == null ? '—' : pct(pt.precision)} hint={`${pt.tp} of ${pt.flagged} flagged are fraud`} />
            <Stat label="Recall" value={pct(pt.recall)} hint={`${pt.tp} of ${q.data.n_fraud} frauds caught`} />
            <Stat label="Missed frauds" value={num(pt.fn)} hint={`${num(pt.fp)} false alarms`} />
            <Stat label="Total cost" value={rupeesShort(pt.cost)} hint={`vs ${rupeesShort(q.data.cost_if_flag_nothing)} if nothing is flagged`} />
          </div>
          <div className="h-64" role="img" aria-label="Precision and recall against the cut-off">
            <ResponsiveContainer>
              <LineChart data={q.data.points} margin={{ left: 0, right: 12, top: 16, bottom: 14 }}>
                <CartesianGrid vertical={false} stroke={C.grid} />
                <XAxis dataKey="t" type="number" domain={[0, 100]} tick={{ fontSize: 11, fill: C.axis }} tickLine={false} axisLine={{ stroke: C.baseline }} label={{ value: 'Cut-off', position: 'insideBottom', offset: -8, fontSize: 11, fill: C.axis }} />
                <YAxis domain={[0, 1]} tick={{ fontSize: 11, fill: C.axis }} tickLine={false} axisLine={false} tickFormatter={(v) => `${Math.round(v * 100)}%`} />
                <Tooltip contentStyle={tipStyle(C)} formatter={(v) => (typeof v === 'number' ? pct(v) : v)} labelFormatter={(l) => `cut-off ${l}`} />
                <Legend wrapperStyle={{ fontSize: 11, paddingTop: 6 }} iconType="plainline" />
                <ReferenceLine x={cur} stroke={C.axis} strokeWidth={1.5} strokeDasharray="6 4"
                  label={{ value: `Cut-off ${cur.toFixed(1)}`, position: 'top', fontSize: 11, fill: C.axis }} />
                <Line dataKey="recall" name="Recall" stroke={C.blue} strokeWidth={2} dot={false} isAnimationActive={false} />
                <Line dataKey="precision" name="Precision" stroke={C.orange} strokeWidth={2} strokeDasharray="8 4" dot={false} connectNulls isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <TableView caption="Precision, recall and flagged claims by cut-off" head={['Cut-off', 'Flagged', 'Precision', 'Recall']}
            rows={q.data.points.filter((p) => Math.abs(p.t - Math.round(p.t / 5) * 5) < 1e-9).map((p) => [p.t.toFixed(0), num(p.flagged), p.precision == null ? '—' : pct(p.precision), pct(p.recall)])} />
          <p className="text-xs text-slate-500">
            {q.data.dataset}. Cost = {num(q.data.cost_investigation)} per claim investigated + a share of the claimed amount of each missed fraud (both assumptions are in .env).
            The slider only explores; it does not change the cut-offs used for the bands (those are in settings).
          </p>
        </div>
      )}
    </Card>
  )
}
