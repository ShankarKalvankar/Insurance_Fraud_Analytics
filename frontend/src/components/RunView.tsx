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
  pending: 'text-slate-500', running: 'text-sky-700', ok: 'text-emerald-700', failed: 'text-red-700', fallback: 'text-amber-700', skipped: 'text-slate-500', waiting: 'text-amber-700',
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
    <div className="space-y-4" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">{runId}</span>
        {d && <StatusBadge status={d.status} />}
        {phase === 'streaming' && <span className="text-sky-700">live</span>}
      </div>
      {error && <ErrorBox error={new Error(error)} />}
      <ol className="space-y-1.5" aria-label="Agent steps">
        {rows.map(({ node, state, step }) => (
          <li key={node} className="grid grid-cols-[1.5rem_9rem_1fr_3rem] items-baseline gap-2 text-sm" data-state={state}>
            <span className={STATE_STYLE[state]} aria-hidden>{STATE_ICON[state]}</span>
            <span className="font-medium">{NODE_LABEL[node]}</span>
            <span className="text-slate-600">
              <span className={`mr-2 text-xs font-medium ${STATE_STYLE[state]}`}>{STATE_TEXT[state]}</span>
              <StepText text={step?.summary} />
            </span>
            <span className="text-right text-xs tabular-nums text-slate-500">{seconds(step)}</span>
          </li>
        ))}
      </ol>
      {detail.isError && <ErrorBox error={detail.error} />}
      {d?.verdict && <VerdictCard d={d} />}
      {waiting && d && <DecisionForm d={d} onDecided={() => { resume(); void qc.invalidateQueries({ queryKey: ['run', runId] }); onChange?.() }} />}
      {d && d.decisions.length > 0 && (
        <Card title="Human decision">
          {d.decisions.map((x, i) => (
            <p key={i} className="text-sm"><strong>{cap(x.decision)}</strong> by {x.decided_by} ({dateTime(x.decided_at)}): {x.comment}</p>
          ))}
          {d.state.final_action && <p className="mt-1 text-sm">Final action: <strong>{ACTION_LABEL[d.state.final_action] ?? d.state.final_action}</strong></p>}
        </Card>
      )}
      {d?.report && <ReportCard runId={runId} claimId={d.claim_id} report={d.report} defaultOpen={reportOpen} />}
      {!d && detail.isPending && <Spinner />}
    </div>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    running: 'bg-sky-100 text-sky-800', waiting_for_approval: 'bg-amber-100 text-amber-800', completed: 'bg-emerald-100 text-emerald-800',
    failed: 'bg-red-100 text-red-800', cleared: 'bg-slate-100 text-slate-700',
  }
  const text: Record<string, string> = { waiting_for_approval: 'Waiting for approval' }
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${map[status] ?? 'bg-slate-100'}`}>{text[status] ?? cap(status)}</span>
}

function VerdictCard({ d }: { d: RunDetail }) {
  const v = d.verdict!
  return (
    <Card title="Verdict" right={<RiskBadge band={cap(v.risk)} />}>
      <div className="space-y-2 text-sm">
        <p>
          Recommended action: <strong>{ACTION_LABEL[v.recommended_action]}</strong>
          <span className="ml-2 text-slate-500">confidence {(v.confidence * 100).toFixed(0)}%</span>
        </p>
        <p>{v.summary}</p>
        <div>
          <div className="text-xs font-semibold uppercase text-slate-500">Reasons</div>
          <ul className="ml-5 list-disc">{v.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
        <div>
          <div className="text-xs font-semibold uppercase text-slate-500">Evidence cited (only items from the claim's own data)</div>
          <ul className="space-y-0.5">
            {v.evidence.map((e) => (
              <li key={e} className="flex gap-2"><code className="shrink-0 rounded bg-slate-100 px-1 text-xs">{e}</code><span>{d.evidence[e] ?? ''}</span></li>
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
    <form onSubmit={submit} className="space-y-3 rounded-lg border-2 border-amber-300 bg-amber-50 p-4" aria-label="Your decision">
      <div>
        <h3 className="text-sm font-semibold">Your decision is needed</h3>
        <p className="text-sm text-slate-700">{waitingStep?.summary}</p>
      </div>
      <fieldset className="flex flex-wrap gap-4 text-sm">
        <legend className="sr-only">Decision</legend>
        {(['approve', 'reject', 'override'] as const).map((x) => (
          <label key={x} className="flex items-center gap-1.5">
            <input type="radio" name="decision" value={x} checked={decision === x} disabled={x === 'approve' && !d.verdict}
              onChange={() => setDecision(x)} />
            {x === 'approve' ? `Approve (${ACTION_LABEL[d.verdict?.recommended_action ?? ''] ?? 'no recommendation'})` : x === 'reject' ? 'Reject the recommendation' : 'Override with another action'}
          </label>
        ))}
      </fieldset>
      {decision === 'override' && (
        <label className="block text-sm">Action
          <select value={action} onChange={(e) => setAction(e.target.value as Action)} className="ml-2 rounded border border-slate-300 bg-white px-2 py-1">
            {ACTIONS.map((a) => <option key={a} value={a}>{ACTION_LABEL[a]}</option>)}
          </select>
        </label>
      )}
      <label className="block text-sm">Comment (required)
        <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={3} required minLength={3}
          className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5" placeholder="Why are you deciding this way?" />
      </label>
      <button disabled={!valid || busy} className="rounded bg-slate-900 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50">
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
      <summary className="inline cursor-pointer">{text.slice(0, SHORT).trimEnd()}… <span className="text-xs text-sky-700 underline">show full text</span></summary>
      <p className="mt-1 whitespace-pre-wrap break-words rounded bg-slate-50 p-2 text-xs text-slate-700" data-testid="step-full-text">{text}</p>
    </details>
  )
}
