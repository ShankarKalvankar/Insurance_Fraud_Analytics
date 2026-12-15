import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Card, Empty, ErrorBox, Spinner, Stat } from '../components/ui'
import { api } from '../lib/api'
import { dateTime, num, pct, rupeesShort } from '../lib/format'
import { chartColors, useTheme } from '../lib/themeContext'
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

// Curves differ by colour AND dash pattern, so they can be told apart without colour vision.
const CURVES = [
  { key: 'xgboost_extended', name: 'Main XGBoost (extended)', color: 'blue', dash: undefined, width: 3 },
  { key: 'xgboost', name: 'Baseline XGBoost (base)', color: 'orange', dash: '8 4', width: 2 },
  { key: 'hybrid', name: 'Baseline hybrid', color: 'purple', dash: '2 3', width: 2 },
  { key: 'rules', name: 'Rules only', color: 'grey', dash: '10 3 2 3', width: 2 },
] as const

export default function ModelMonitor() {
  const m = useQuery({ queryKey: ['model-metrics-curves'], queryFn: () => api<ModelMetricsFull>('/model/metrics?curves=true') })
  const [dataset, setDataset] = useState<Dataset>('holdout_live_health')
  if (m.isPending) return <Spinner text="Loading model metrics…" />
  if (m.isError) {
    const none = (m.error as { status?: number }).status === 404
    return none
      ? <Empty title="No trained model yet.">Run <code>python backend/scripts/train_models.py</code>, then <code>score_all.py</code>.</Empty>
      : <ErrorBox error={m.error} retry={() => m.refetch()} />
  }
  const d = m.data
  const ev = d[dataset]
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h1 className="text-xl font-semibold">Model monitor</h1>
        <div role="group" aria-label="Dataset" className="flex gap-1 text-sm">
          {([['holdout_live_health', 'Holdout (9,347 claims, answer key)'], ['validation_time_split', 'Validation (time split)']] as const).map(([k, label]) => (
            <button key={k} onClick={() => setDataset(k)} aria-pressed={dataset === k}
              className={`rounded border px-2.5 py-1 ${dataset === k ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'}`}>
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Main model" value={<span className="text-base">{d.model_version}</span>} hint={`trained ${dateTime(d.trained_at)} · seed ${d.seed}`} />
        <Stat label="ML share of the risk score" value={`${Math.round(d.extended_model.hybrid_ml_weight * 100)}%`} hint="chosen on validation data" />
        <Stat label="High cut-off" value={d.thresholds.hybrid.toFixed(1)} hint="cost-optimal on validation" />
        <Stat label="Medium cut-off" value={d.thresholds.medium_hybrid.toFixed(1)} hint={`High + Medium catch ${pct(d.settings.medium_target_recall, 0)} of validation frauds`} />
      </div>

      <Comparison ev={ev} d={d} dataset={dataset} />
      <Curves ev={ev} dataset={dataset} />
      <div className="grid gap-5 lg:grid-cols-2">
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
    <Card title={`Metrics comparison, ${dataset === 'holdout_live_health' ? 'holdout' : 'validation'} (${num(first.n)} claims, ${first.n_fraud} frauds)`}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase text-slate-500">
              <th className="py-1 pr-3">Model</th><th className="pr-3">Role</th>
              <th className="pr-3 text-right">ROC-AUC</th><th className="pr-3 text-right">PR-AUC</th><th className="pr-3 text-right">Recall in top 5%</th>
              <th className="pr-3 text-right">Flagged</th><th className="pr-3 text-right">Precision</th><th className="text-right">Recall</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const x = ev[r.key]
              return (
                <tr key={r.key} className={`border-t border-slate-100 ${r.role === 'MAIN' ? 'font-medium' : ''}`}>
                  <td className="py-1 pr-3">{r.name}</td>
                  <td className="pr-3"><RoleTag role={r.role} /></td>
                  <Num v={x.roc_auc} top={x.roc_auc === bests.roc_auc} />
                  <Num v={x.pr_auc} top={x.pr_auc === bests.pr_auc} />
                  <Num v={x.recall_at_top5pct} pct top={x.recall_at_top5pct === bests.recall_at_top5pct} />
                  <td className="pr-3 text-right tabular-nums">{num(x.flagged)}</td>
                  <td className="pr-3 text-right tabular-nums">{pct(x.precision)}</td>
                  <td className="text-right tabular-nums">{pct(x.recall)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        ✓ marks the best value in each ranking column. Flagged, precision and recall use each model’s own cut-off, chosen on validation data.
        {dataset === 'validation_time_split' && ' On this tab the cut-offs were tuned on the same data, so those three columns are optimistic.'}
        {' '}The main model uses {Math.round(d.extended_model.hybrid_ml_weight * 100)}% ML, so its risk score ranks like the ML score alone (percentile steps can differ slightly in the third decimal).
      </p>
    </Card>
  )
}

function RoleTag({ role }: { role: string }) {
  const cls = role === 'MAIN' ? 'bg-sky-100 text-sky-800' : role === 'BASELINE' ? 'bg-slate-200 text-slate-700' : 'text-slate-500'
  return <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${cls}`}>{role === 'OTHER' ? 'reference' : role}</span>
}

function Num({ v, top, pct: asPct }: { v: number; top: boolean; pct?: boolean }) {
  return <td className={`pr-3 text-right tabular-nums ${top ? 'font-semibold text-emerald-700' : ''}`}>{asPct ? pct(v) : v.toFixed(3)}{top ? ' ✓' : ''}</td>
}

function Curves({ ev, dataset }: { ev: Record<string, ModelEval>; dataset: Dataset }) {
  const { theme } = useTheme()
  const C = chartColors(theme)
  const [on, setOn] = useState<Record<string, boolean>>({ xgboost_extended: true, xgboost: true, hybrid: false, rules: true })
  const avail = CURVES.filter((c) => ev[c.key]?.pr_curve)
  if (avail.length === 0) return null
  const tip = { background: C.tipBg, borderColor: C.tipBorder, color: C.tipText }
  const chart = (kind: 'pr_curve' | 'roc_curve', xl: string, yl: string, title: string) => (
    <div>
      <h3 className="mb-1 text-sm font-medium text-slate-700">{title}</h3>
      <div className="h-64" role="img" aria-label={`${title} for the selected models`}>
        <ResponsiveContainer>
          <LineChart margin={{ left: 0, right: 12, top: 8, bottom: 14 }}>
            <CartesianGrid strokeDasharray="3 3" stroke={C.grid} />
            <XAxis type="number" dataKey="x" domain={[0, 1]} tick={{ fontSize: 11, fill: C.axis }} label={{ value: xl, position: 'insideBottom', offset: -8, fontSize: 11, fill: C.axis }} />
            <YAxis type="number" domain={[0, 1]} tick={{ fontSize: 11, fill: C.axis }} label={{ value: yl, angle: -90, position: 'insideLeft', fontSize: 11, fill: C.axis }} />
            <Tooltip contentStyle={tip} formatter={(v) => (typeof v === 'number' ? v.toFixed(3) : v)} labelFormatter={(l) => `${xl} ${Number(l).toFixed(3)}`} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {kind === 'roc_curve' && <Line data={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} dataKey="y" name="Chance" stroke={C.axis} strokeDasharray="1 4" dot={false} isAnimationActive={false} legendType="plainline" />}
            {avail.filter((c) => on[c.key]).map((c) => (
              <Line key={c.key} data={(ev[c.key][kind] ?? []).map(([x, y]) => ({ x, y }))} dataKey="y" name={c.name}
                stroke={C[c.color]} strokeWidth={c.width} strokeDasharray={c.dash} dot={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
  return (
    <Card title={`Precision–recall and ROC curves, ${dataset === 'holdout_live_health' ? 'holdout' : 'validation'}`}
      right={
        <div className="flex flex-wrap gap-3 text-xs">
          {avail.map((c) => (
            <label key={c.key} className="flex items-center gap-1">
              <input type="checkbox" checked={!!on[c.key]} onChange={(e) => setOn({ ...on, [c.key]: e.target.checked })} /> {c.name}
            </label>
          ))}
        </div>
      }>
      <div className="grid gap-5 lg:grid-cols-2">
        {chart('pr_curve', 'Recall', 'Precision', 'Precision–recall')}
        {chart('roc_curve', 'False-positive rate', 'True-positive rate', 'ROC')}
      </div>
      <p className="mt-2 text-xs text-slate-500">Frauds are rare (about 2%), so the precision–recall curve is the more telling one: a random ranking sits at the base rate near the bottom.</p>
    </Card>
  )
}

function Importance({ d }: { d: ModelMetricsFull }) {
  const [which, setWhich] = useState<'main' | 'base'>('main')
  const rows = (which === 'main' ? d.feature_importance : d.feature_importance_base).slice(0, 12)
  const max = Math.max(...rows.map((r) => r.gain), 1e-9)
  return (
    <Card title="Feature importance (XGBoost gain)" right={
      <div role="group" aria-label="Model" className="flex gap-1 text-xs">
        {(['main', 'base'] as const).map((k) => (
          <button key={k} aria-pressed={which === k} onClick={() => setWhich(k)}
            className={`rounded border px-2 py-0.5 ${which === k ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 hover:bg-slate-100'}`}>{k === 'main' ? 'Main' : 'Baseline'}</button>
        ))}
      </div>}>
      <ul className="space-y-1.5">
        {rows.map((r) => (
          <li key={r.feature} className="grid grid-cols-[11rem_1fr_3.5rem] items-center gap-2 text-sm">
            <span className="truncate" title={r.feature}>{r.feature}</span>
            <div className="h-3 rounded bg-slate-100"><div className="h-3 rounded bg-sky-600" style={{ width: `${(r.gain / max) * 100}%` }} /></div>
            <span className="text-right tabular-nums text-slate-600">{r.gain.toFixed(0)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-slate-500">Gain shows what the model relies on, not cause and effect. severity_ratio was removed from the main model because it leaks the label.</p>
    </Card>
  )
}

function WeightGrid({ d }: { d: ModelMetricsFull }) {
  const g = d.extended_model.weight_grid
  const chosen = String(d.extended_model.hybrid_ml_weight)
  return (
    <Card title="ML weight in the risk score (chosen on validation)">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs uppercase text-slate-500">
            <th rowSpan={2} className="py-1 pr-2 text-left">ML weight</th><th colSpan={2} className="text-center">Validation</th><th colSpan={2} className="text-center">Holdout (reading only)</th>
          </tr>
          <tr className="text-xs uppercase text-slate-500"><th className="text-right">PR-AUC</th><th className="text-right">R@5%</th><th className="text-right">PR-AUC</th><th className="text-right">R@5%</th></tr>
        </thead>
        <tbody>
          {Object.entries(g).map(([w, r]) => (
            <tr key={w} className={`border-t border-slate-100 ${w === chosen ? 'font-semibold' : ''}`}>
              <td className="py-1 pr-2">{Math.round(Number(w) * 100)}%{w === chosen ? ' ✓ chosen' : ''}</td>
              <td className="text-right tabular-nums">{r.validation.pr_auc.toFixed(3)}</td><td className="text-right tabular-nums">{pct(r.validation.recall_at_top5pct)}</td>
              <td className="text-right tabular-nums">{r.holdout.pr_auc.toFixed(3)}</td><td className="text-right tabular-nums">{pct(r.holdout.recall_at_top5pct)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-slate-500">{d.extended_model.weight_policy}. Every share of rule score lowered both ranking measures, so the rule score is kept as an explanation (rule factors on each claim) rather than added to the ranking.</p>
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
            <label htmlFor="thr" className="text-sm font-medium">Risk-score cut-off: <span className="tabular-nums">{cur.toFixed(1)}</span></label>
            <input id="thr" type="range" min={0} max={100} step={0.5} value={cur} onChange={(e) => setT(Number(e.target.value))}
              aria-valuetext={`cut-off ${cur.toFixed(1)}`} className="mt-1 w-full" />
            <div className="mt-1 flex flex-wrap gap-2 text-xs">
              <button onClick={() => setT(high)} className="rounded border border-slate-300 px-2 py-0.5 hover:bg-slate-100">▲ High cut-off ({high.toFixed(1)})</button>
              <button onClick={() => setT(medium)} className="rounded border border-slate-300 px-2 py-0.5 hover:bg-slate-100">◆ Medium cut-off ({medium.toFixed(1)})</button>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5" data-testid="sweep-stats">
            <Stat label="Flagged" value={num(pt.flagged)} hint={`${pct(pt.flagged / q.data.n)} of ${num(q.data.n)} claims`} />
            <Stat label="Precision" value={pt.precision == null ? '—' : pct(pt.precision)} hint={`${pt.tp} of ${pt.flagged} flagged are fraud`} />
            <Stat label="Recall" value={pct(pt.recall)} hint={`${pt.tp} of ${q.data.n_fraud} frauds caught`} />
            <Stat label="Missed frauds" value={num(pt.fn)} hint={`${num(pt.fp)} false alarms`} />
            <Stat label="Total cost" value={rupeesShort(pt.cost)} hint={`vs ${rupeesShort(q.data.cost_if_flag_nothing)} if nothing is flagged`} />
          </div>
          <div className="h-56" role="img" aria-label="Precision and recall against the cut-off">
            <ResponsiveContainer>
              <LineChart data={q.data.points} margin={{ left: 0, right: 12, top: 8, bottom: 14 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={C.grid} />
                <XAxis dataKey="t" type="number" domain={[0, 100]} tick={{ fontSize: 11, fill: C.axis }} label={{ value: 'Cut-off', position: 'insideBottom', offset: -8, fontSize: 11, fill: C.axis }} />
                <YAxis domain={[0, 1]} tick={{ fontSize: 11, fill: C.axis }} tickFormatter={(v) => `${Math.round(v * 100)}%`} />
                <Tooltip contentStyle={{ background: C.tipBg, borderColor: C.tipBorder, color: C.tipText }} formatter={(v) => (typeof v === 'number' ? pct(v) : v)} labelFormatter={(l) => `cut-off ${l}`} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <ReferenceLine x={cur} stroke={C.axis} strokeDasharray="4 2" />
                <Line dataKey="recall" name="Recall" stroke={C.blue} strokeWidth={2.5} dot={false} isAnimationActive={false} />
                <Line dataKey="precision" name="Precision" stroke={C.orange} strokeWidth={2} strokeDasharray="8 4" dot={false} connectNulls isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <p className="text-xs text-slate-500">
            {q.data.dataset}. Cost = {num(q.data.cost_investigation)} per claim investigated + a share of the claimed amount of each missed fraud (both assumptions are in .env).
            The slider only explores; it does not change the cut-offs used for the bands (those are in settings).
          </p>
        </div>
      )}
    </Card>
  )
}
