import { useEffect, useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../lib/api'
import { dateTime } from '../lib/format'
import type { Action, RunDetail, RunStep } from '../lib/types'
import { ACTION_LABEL, NODES, cap } from '../lib/runUi'
import { useRunStream } from '../lib/useRunStream'
import ReportCard from './ReportCard'
import { useToast } from './toastContext'
import { Card, ErrorBox, RiskBadge, Spinner } from './ui'

const NODE_LABEL: Record<string, string> = {
  score: 'Score', enrich: 'Enrich (tools)', doc_check: 'Document check', investigate: 'Investigate', approve: 'Human approval', report: 'Report',
}

type NodeState = 'pending' | 'running' | 'ok' | 'failed' | 'fallback' | 'skipped' | 'waiting'

function nodeStates(steps: RunStep[], streaming: boolean, cleared: boolean): { node: string; state: NodeState; step?: RunStep }[] {
  let runningAssigned = false
  return NODES.map((node) => {
    const mine = steps.filter((s) => s.node === node)
    const step = mine[mine.length - 1]
    if (step) {
      const state: NodeState = step.status === 'waiting_for_approval' ? 'waiting' : (step.status as NodeState)
      return { node, state, step }
    }
    if (cleared && node !== 'score') return { node, state: 'skipped' as NodeState }
    if (streaming && !runningAssigned) {
      runningAssigned = true
      return { node, state: 'running' as NodeState }
    }
    return { node, state: 'pending' as NodeState }
  })
}

const STATE_TEXT: Record<NodeState, string> = {
  pending: 'Pending', running: 'Running…', ok: 'Done', failed: 'Failed', fallback: 'Fallback (model wording rejected)', skipped: 'Skipped', waiting: 'Waiting for your decision',
}
const STATE_STYLE: Record<NodeState, string> = {
  pending: 'text-slate-500', running: 'text-blue-700', ok: 'text-emerald-700', failed: 'text-red-700', fallback: 'text-amber-700', skipped: 'text-slate-500', waiting: 'text-amber-700',
}
/** The round marker of each step; the shape inside says the state too (not colour alone). */
const STATE_DOT: Record<NodeState, string> = {
  pending: 'bg-white text-slate-400 ring-slate-200',
  running: 'bg-blue-50 text-blue-600 ring-blue-300',
  ok: 'bg-emerald-50 text-emerald-600 ring-emerald-200',
  failed: 'bg-red-50 text-red-600 ring-red-200',
  fallback: 'bg-amber-50 text-amber-600 ring-amber-200',
  skipped: 'bg-slate-50 text-slate-400 ring-slate-200',
  waiting: 'bg-amber-50 text-amber-600 ring-amber-300 animate-attention',
}
const STATE_ICON: Record<NodeState, string> = { pending: '○', running: '◔', ok: '✓', failed: '✕', fallback: '↺', skipped: '–', waiting: '⏸' }

function seconds(s?: RunStep): string {
  if (!s?.started_at || !s.finished_at) return ''
  const d = (Date.parse(s.finished_at) - Date.parse(s.started_at)) / 1000
  return d >= 0 ? `${d.toFixed(1)}s` : ''
}

/** Live view of one run: step progress, verdict, evidence, decision form, report. Works for running and finished runs. */
export default function RunView({ runId, onChange, reportOpen = false }: { runId: string; onChange?: () => void; reportOpen?: boolean }) {
  const qc = useQueryClient()
  const { steps, phase, error, resume } = useRunStream(runId)
  const detail = useQuery({ queryKey: ['run', runId], queryFn: () => api<RunDetail>(`/runs/${runId}`) })

  // refresh verdict/report/decisions whenever a step arrives or the stream changes phase
  useEffect(() => {
    void qc.invalidateQueries({ queryKey: ['run', runId] })
    if (phase === 'done' || phase === 'waiting') onChange?.()
  }, [steps.length, phase]) // eslint-disable-line react-hooks/exhaustive-deps

  const d = detail.data
  const cleared = d?.status === 'cleared'
  const rows = nodeStates(steps, phase === 'streaming', cleared)
  const waiting = d?.status === 'waiting_for_approval' && phase !== 'streaming'

  return (
    <div className="space-y-5" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-mono text-xs font-medium text-slate-600">{runId}</span>
        {d && <StatusBadge status={d.status} />}
        {phase === 'streaming' && <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700"><span aria-hidden="true" className="live-dot" />live</span>}
      </div>
      {error && <ErrorBox error={new Error(error)} />}
      <ol className="relative" aria-label="Agent steps">
        {rows.map(({ node, state, step }, i) => (
          <li key={node} className="relative grid grid-cols-[2rem_8.5rem_1fr_3rem] items-start gap-x-3 pb-4 text-sm last:pb-0" data-state={state}>
            {i < rows.length - 1 && <span aria-hidden="true" className={`absolute top-8 bottom-0 left-[15px] w-px transition-colors duration-500 ${state === 'ok' ? 'bg-emerald-200' : 'bg-slate-200'}`} />}
            <span aria-hidden className={`relative z-10 grid h-8 w-8 place-items-center rounded-full text-[13px] font-semibold ring-1 transition-colors duration-300 ${STATE_DOT[state]}`}>
              {state === 'running'
                ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
                : <span key={state} className={state === 'ok' || state === 'failed' ? 'animate-pop' : ''}>{STATE_ICON[state]}</span>}
            </span>
            <span className={`pt-1.5 font-medium ${state === 'pending' || state === 'skipped' ? 'text-slate-500' : 'text-slate-800'}`}>{NODE_LABEL[node]}</span>
            <span className="min-w-0 pt-1.5 text-slate-600">
              <span className={`mr-2 text-xs font-semibold ${STATE_STYLE[state]}`}>{STATE_TEXT[state]}</span>
              <StepText text={step?.summary} />
            </span>
            <span className="pt-2 text-right text-xs text-slate-500 tabular-nums">{seconds(step)}</span>
          </li>
        ))}
      </ol>
      {detail.isError && <ErrorBox error={detail.error} />}
      {d?.verdict && <VerdictCard d={d} />}
      {waiting && d && <DecisionForm d={d} onDecided={() => { resume(); void qc.invalidateQueries({ queryKey: ['run', runId] }); onChange?.() }} />}
      {d && d.decisions.length > 0 && (
        <Card title="Human decision" className="animate-fade-up">
          <div className="space-y-2">
            {d.decisions.map((x, i) => (
              <p key={i} className="text-sm text-slate-700"><strong className="text-slate-900">{cap(x.decision)}</strong> by {x.decided_by} <span className="text-slate-500">({dateTime(x.decided_at)})</span>: {x.comment}</p>
            ))}
            {d.state.final_action && <p className="text-sm">Final action: <span className="ml-1 rounded-md bg-slate-900 px-2 py-0.5 text-xs font-semibold text-white">{ACTION_LABEL[d.state.final_action] ?? d.state.final_action}</span></p>}
          </div>
        </Card>
      )}
      {d?.report && <ReportCard runId={runId} claimId={d.claim_id} report={d.report} defaultOpen={reportOpen} />}
      {!d && detail.isPending && <Spinner />}
    </div>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, { cls: string; dot: string }> = {
    running: { cls: 'bg-blue-50 text-blue-700 ring-blue-200', dot: 'bg-blue-500 animate-pulse' },
    waiting_for_approval: { cls: 'bg-amber-50 text-amber-800 ring-amber-200', dot: 'bg-amber-500 animate-pulse' },
    completed: { cls: 'bg-emerald-50 text-emerald-700 ring-emerald-200', dot: 'bg-emerald-500' },
    failed: { cls: 'bg-red-50 text-red-700 ring-red-200', dot: 'bg-red-500' },
    cleared: { cls: 'bg-slate-100 text-slate-700 ring-slate-200', dot: 'bg-slate-400' },
  }
  const text: Record<string, string> = { waiting_for_approval: 'Waiting for approval' }
  const m = map[status] ?? { cls: 'bg-slate-100 text-slate-700 ring-slate-200', dot: 'bg-slate-400' }
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${m.cls}`}>
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${m.dot}`} />{text[status] ?? cap(status)}
    </span>
  )
}

function VerdictCard({ d }: { d: RunDetail }) {
  const v = d.verdict!
  return (
    <Card title="Verdict" right={<RiskBadge band={cap(v.risk)} />} className="animate-fade-up">
      <div className="space-y-4 text-sm">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg bg-slate-50 px-4 py-3">
          <p className="text-slate-600">Recommended action: <strong className="text-slate-900">{ACTION_LABEL[v.recommended_action]}</strong></p>
          <div className="flex items-center gap-2 text-slate-500">
            <span>confidence {(v.confidence * 100).toFixed(0)}%</span>
            <span aria-hidden="true" className="h-1.5 w-20 rounded-full bg-slate-200"><span className="animate-grow-x block h-1.5 origin-left rounded-full bg-slate-500" style={{ width: `${v.confidence * 100}%` }} /></span>
          </div>
        </div>
        <p className="leading-relaxed text-slate-700">{v.summary}</p>
        <div>
          <div className="eyebrow mb-1.5">Reasons</div>
          <ul className="ml-5 list-disc space-y-1 text-slate-700 marker:text-slate-400">{v.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
        <div>
          <div className="eyebrow mb-1.5">Evidence cited (only items from the claim's own data)</div>
          <ul className="space-y-1.5">
            {v.evidence.map((e) => (
              <li key={e} className="flex gap-2"><code className="h-fit shrink-0 rounded-md bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700 ring-1 ring-slate-200 ring-inset">{e}</code><span className="text-slate-700">{d.evidence[e] ?? ''}</span></li>
            ))}
          </ul>
        </div>
      </div>
    </Card>
  )
}

const ACTIONS: Action[] = ['clear', 'request_documents', 'hold', 'refer_to_siu']

function DecisionForm({ d, onDecided }: { d: RunDetail; onDecided: () => void }) {
  const toast = useToast()
  const waitingStep = [...d.steps].reverse().find((s) => s.status === 'waiting_for_approval')
  const [decision, setDecision] = useState<'approve' | 'reject' | 'override'>(d.verdict ? 'approve' : 'override')
  const [action, setAction] = useState<Action>('hold')
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const valid = comment.trim().length >= 3 && (decision !== 'override' || !!action)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!valid) return
    setBusy(true)
    try {
      await api(`/runs/${d.run_id}/decision`, {
        method: 'POST',
        body: JSON.stringify({ decision, comment: comment.trim(), override_action: decision === 'override' ? action : null }),
      })
      toast('ok', `Decision recorded: ${decision}`)
      onDecided()
    } catch (ex) {
      toast('error', ex instanceof Error ? ex.message : 'Could not record the decision')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="animate-fade-up space-y-4 rounded-xl border border-amber-300 bg-amber-50 p-5 shadow-card" aria-label="Your decision">
      <div className="flex gap-3">
        <span aria-hidden="true" className="animate-attention grid h-9 w-9 shrink-0 place-items-center rounded-full bg-amber-100 text-amber-700 ring-1 ring-amber-300">⏸</span>
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Your decision is needed</h3>
          <p className="text-sm text-slate-700">{waitingStep?.summary}</p>
        </div>
      </div>
      <fieldset className="flex flex-wrap gap-2 text-sm">
        <legend className="sr-only">Decision</legend>
        {(['approve', 'reject', 'override'] as const).map((x) => (
          <label key={x} className="flex cursor-pointer items-center gap-2 rounded-lg border border-amber-200 bg-white/70 px-3 py-2 text-slate-700 transition-colors hover:border-amber-300 has-checked:border-amber-400 has-checked:bg-white has-checked:font-medium has-checked:text-slate-900 has-checked:shadow-xs has-disabled:cursor-not-allowed has-disabled:opacity-50">
            <input type="radio" name="decision" value={x} checked={decision === x} disabled={x === 'approve' && !d.verdict}
              onChange={() => setDecision(x)} className="accent-amber-600" />
            {x === 'approve' ? `Approve (${ACTION_LABEL[d.verdict?.recommended_action ?? ''] ?? 'no recommendation'})` : x === 'reject' ? 'Reject the recommendation' : 'Override with another action'}
          </label>
        ))}
      </fieldset>
      {decision === 'override' && (
        <label className="animate-slide-down block text-sm font-medium text-slate-700">Action
          <select value={action} onChange={(e) => setAction(e.target.value as Action)} className="field ml-2">
            {ACTIONS.map((a) => <option key={a} value={a}>{ACTION_LABEL[a]}</option>)}
          </select>
        </label>
      )}
      <label className="block text-sm font-medium text-slate-700">Comment (required)
        <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={3} required minLength={3}
          className="field mt-1.5 w-full font-normal" placeholder="Why are you deciding this way?" />
      </label>
      <button disabled={!valid || busy} className="btn btn-primary px-4">
        {busy ? 'Saving…' : 'Submit decision'}
      </button>
    </form>
  )
}

const SHORT = 110

/** One line when the text is short; otherwise the start of it with the full text one click away (never cut off). */
export function StepText({ text }: { text?: string | null }) {
  if (!text) return null
  if (text.length <= SHORT) return <>{text}</>
  return (
    <details className="inline align-top">
      <summary className="inline cursor-pointer">{text.slice(0, SHORT).trimEnd()}… <span className="text-xs font-medium text-blue-700 underline underline-offset-2">show full text</span></summary>
      <p className="animate-slide-down mt-1.5 rounded-lg bg-slate-50 p-2.5 text-xs break-words whitespace-pre-wrap text-slate-700 ring-1 ring-slate-200 ring-inset" data-testid="step-full-text">{text}</p>
    </details>
  )
}
