import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, downloadFile } from '../lib/api'
import { dateTime, num, rupees } from '../lib/format'
import type { Page, UploadedRow, UploadInfo, UploadSummary } from '../lib/types'
import Pager from './Pager'
import { Card, Empty, ErrorBox, RiskBadge, Spinner } from './ui'
import { useToast } from './toastContext'

const STEPS = ['Uploaded', 'Validated', 'Scored', 'Investigated', 'Decision'] as const
const PAGE = 50

/** Where the upload is: Uploaded → Validated → Scored → Investigated → Decision. Text and marks, not colour alone. */
export function Stepper({ u }: { u: UploadInfo }) {
  const p = u.progress
  const done: Record<string, boolean> = {
    Uploaded: p.uploaded,
    Validated: p.validated,
    Scored: p.scored,
    Investigated: p.total > 0 && p.investigated >= p.total,
    Decision: p.total > 0 && p.decided >= p.total,
  }
  const note: Record<string, string> = {
    Scored: u.status === 'failed' ? 'Failed' : p.scored ? `${u.scored} claim${u.scored === 1 ? '' : 's'}` : p.total ? 'Scoring…' : 'Nothing to score',
    Investigated: `${p.investigated} of ${p.total}`,
    Decision: `${p.decided} of ${p.total}`,
  }
  const current = STEPS.find((s) => !done[s])
  const finished = STEPS.filter((s) => done[s]).length
  return (
    <div>
      <ol aria-label="Upload progress" className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {STEPS.map((s) => (
          <li key={s} aria-current={s === current ? 'step' : undefined} className={done[s] ? 'text-emerald-700' : s === current ? 'font-medium text-slate-900' : 'text-slate-500'}>
            <span aria-hidden="true">{done[s] ? '✓' : s === current ? '◔' : '○'} </span>{s}
            {note[s] && <span className="ml-1 text-xs text-slate-500">({note[s]})</span>}
          </li>
        ))}
      </ol>
      <div role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={STEPS.length} aria-valuenow={finished} className="mt-2 h-1.5 rounded bg-slate-200">
        <div className={`h-1.5 rounded ${u.status === 'failed' ? 'bg-red-500' : 'bg-emerald-600'}`} style={{ width: `${(finished / STEPS.length) * 100}%` }} />
      </div>
    </div>
  )
}

export function Counts({ u }: { u: UploadInfo }) {
  const chip = 'rounded bg-slate-100 px-2 py-1 text-xs'
  return (
    <div className="flex flex-wrap gap-2">
      <span className={chip}>{u.rows_total} row{u.rows_total === 1 ? '' : 's'}</span>
      <span className={`${chip} bg-emerald-100 text-emerald-800`}>✓ {u.rows_accepted} accepted</span>
      <span className={`${chip} ${u.rows_rejected ? 'bg-red-100 text-red-800' : ''}`}>{u.rows_rejected ? '✕ ' : ''}{u.rows_rejected} rejected</span>
      <span className={`${chip} bg-red-100 text-red-800`}>▲ {u.high} High</span>
      <span className={`${chip} bg-amber-100 text-amber-800`}>◆ {u.medium} Medium</span>
      <span className={`${chip} bg-emerald-100 text-emerald-800`}>● {u.low} Low</span>
      {u.limited_data > 0 && <span className={`${chip} bg-amber-100 text-amber-900`}>⚠ {u.limited_data} limited data</span>}
    </div>
  )
}

/** What the upload came to, in plain words: bands, money in High/Medium claims, the most common reasons, the top claims. */
export function SummaryBox({ uploadId, scored, onOpen }: { uploadId: string; scored: boolean; onOpen: (claimId: string) => void }) {
  const q = useQuery({ queryKey: ['uploads', 'summary', uploadId, scored], queryFn: () => api<UploadSummary>(`/uploads/${uploadId}/summary`) })
  if (q.isPending) return <Spinner rows={2} text="Summarising…" />
  if (q.isError) return <ErrorBox error={q.error} retry={() => q.refetch()} />
  const s = q.data
  return (
    <section aria-label="Upload summary" className="space-y-2 rounded border border-sky-200 bg-sky-50 p-3 text-sm">
      <h3 className="font-medium">Summary</h3>
      <p>{s.text}</p>
      {s.flagged_claims > 0 && <p>Claimed amount in the High and Medium claims: <strong>{rupees(s.flagged_amount)}</strong>.</p>}
      {s.limited_data > 0 && <p className="text-amber-900">⚠ {s.limited_data} claim(s) used default values because the policy was not found, so read their scores with care.</p>}
      {s.top_reasons.length > 0 && (
        <div>
          <p className="font-medium">Why claims were flagged (High and Medium)</p>
          <ul className="list-disc pl-5">{s.top_reasons.map((r) => <li key={r.reason}>{r.reason}: {r.claims} claim{r.claims === 1 ? '' : 's'}</li>)}</ul>
        </div>
      )}
      {s.top_claims.length > 0 && (
        <div>
          <p className="font-medium">Look at these first</p>
          <ul className="space-y-1">{s.top_claims.map((c) => (
            <li key={c.claim_id}>
              <button onClick={() => onOpen(c.claim_id)} className="font-medium text-sky-700 hover:underline">{c.claim_id}</button>{' '}
              <RiskBadge band={c.risk_band} /> <span className="tabular-nums">{rupees(c.claim_amount)}</span>
              {c.why.length > 0 && <span className="text-slate-700"> — {c.why.join('; ')}</span>}
            </li>
          ))}</ul>
        </div>
      )}
    </section>
  )
}

function Errors({ u }: { u: UploadInfo }) {
  const toast = useToast()
  const errs = u.errors ?? []
  if (!u.errors_total) return null
  const get = () => downloadFile(`/uploads/${u.upload_id}/rejected`, `${u.upload_id}_rejected_rows.csv`).catch((e) => toast('error', e.message))
  return (
    <div role="alert" className="space-y-2 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-900">
      <p className="font-medium">
        {u.rows_rejected} row{u.rows_rejected === 1 ? ' was' : 's were'} rejected ({u.errors_total} problem{u.errors_total === 1 ? '' : 's'}).
        {u.rows_accepted > 0 && ' The valid rows were accepted and are already saved.'}
      </p>
      <div className="max-h-56 overflow-auto rounded border border-red-200 bg-white">
        <table className="w-full text-left text-xs text-slate-800">
          <thead className="sticky top-0 bg-red-100 uppercase"><tr><th className="px-2 py-1">Row</th><th className="px-2">Column</th><th className="px-2">Reason</th></tr></thead>
          <tbody>{errs.slice(0, 200).map((e, i) => (
            <tr key={`${e.row}-${e.column}-${i}`} className="border-t border-red-100"><td className="px-2 py-1 tabular-nums">{e.row}</td><td className="px-2">{e.column}</td><td className="px-2">{e.reason}</td></tr>
          ))}</tbody>
        </table>
      </div>
      {u.errors_total > errs.length && <p className="text-xs">Showing {errs.length} of {u.errors_total} problems.</p>}
      <p>
        Fix the rejected rows and upload them again: <button onClick={get} className="font-medium underline">download the rejected rows (CSV)</button> (it lists the reasons; fix the cells, keep the columns, and upload that file).
      </p>
    </div>
  )
}

/** The upload that is selected: stage, counts, row errors and the scored claims (click a row to open the side panel). */
export default function UploadResults({ uploadId, onOpen, selected }: { uploadId: string; onOpen: (claimId: string) => void; selected: string | null }) {
  const toast = useToast()
  const [band, setBand] = useState('')
  const [page, setPage] = useState(1)
  const up = useQuery({
    queryKey: ['uploads', 'detail', uploadId],
    queryFn: () => api<UploadInfo>(`/uploads/${uploadId}`),
    refetchInterval: (q) => (q.state.data && !['scored', 'failed'].includes(q.state.data.status) ? 1000 : false),
  })
  const scored = up.data?.status === 'scored'
  const rows = useQuery({
    queryKey: ['upload-claims', uploadId, band, page, scored],
    queryFn: () => api<Page<UploadedRow>>(`/uploads/${uploadId}/claims?page=${page}&page_size=${PAGE}${band ? `&risk_band=${band}` : ''}`),
    enabled: !!up.data && up.data.rows_accepted > 0,
    placeholderData: (p) => p,
  })
  if (up.isPending) return <Spinner text="Loading the upload…" rows={3} />
  if (up.isError) return <ErrorBox error={up.error} retry={() => up.refetch()} />
  const u = up.data
  const exportIt = () => downloadFile(`/uploads/${uploadId}/export`, `${uploadId}_results.csv`).catch((e) => toast('error', e.message))
  return (
    <Card
      title={`${u.kind === 'single' ? 'Single claim' : (u.file_name ?? 'Upload')} · ${u.upload_id}`}
      right={<span className="text-xs text-slate-500">{dateTime(u.created_at)} by {u.created_by}</span>}
    >
      <div className="space-y-3">
        <Stepper u={u} />
        <Counts u={u} />
        {u.status === 'failed' && <p role="alert" className="rounded border border-red-200 bg-red-50 p-2 text-sm text-red-900">{u.detail}</p>}
        {u.detail && u.status !== 'failed' && <p className="text-xs text-slate-600">{u.detail}</p>}
        <Errors u={u} />
        {u.rows_accepted > 0 && <SummaryBox uploadId={uploadId} scored={scored} onOpen={onOpen} />}
        {u.rows_accepted === 0 && u.errors_total === 0 && <Empty title="No claims in this upload." />}
        {u.rows_accepted > 0 && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div role="group" aria-label="Risk filter" className="flex items-center gap-1 text-xs">
                <span className="mr-1 uppercase text-slate-500">Risk</span>
                {['', 'High', 'Medium', 'Low'].map((b) => (
                  <button key={b || 'all'} aria-pressed={band === b} onClick={() => { setBand(b); setPage(1) }}
                    className={`rounded-full border px-2.5 py-0.5 ${band === b ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'}`}>{b || 'All'}</button>
                ))}
              </div>
              <button onClick={exportIt} className="rounded border border-slate-300 bg-white px-2 py-1 text-xs hover:bg-slate-100">Download results (CSV)</button>
            </div>
            {rows.isError && <ErrorBox error={rows.error} retry={() => rows.refetch()} />}
            {rows.isPending && <Spinner rows={3} text="Loading claims…" />}
            {rows.data && rows.data.items.length === 0 && <Empty title="No claims match this filter." />}
            {rows.data && rows.data.items.length > 0 && (
              <>
                <div className="overflow-x-auto rounded border border-slate-200">
                  <table className="w-full text-sm">
                    <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                      <tr><th className="px-3 py-2">Claim</th><th>Policy</th><th>Hospital</th><th>Procedure</th><th className="text-right">Amount</th><th className="text-right">Hybrid</th><th className="px-3">Risk</th><th title="High/Medium: why it was flagged. Low: why it is Low.">Why this band</th><th>Data</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                      {rows.data.items.map((r) => (
                        <tr key={r.claim_id} tabIndex={0} aria-selected={selected === r.claim_id}
                          onClick={() => onOpen(r.claim_id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen(r.claim_id) } }}
                          className={`cursor-pointer border-t border-slate-100 hover:bg-sky-50 focus:bg-sky-50 focus:outline-none ${selected === r.claim_id ? 'bg-sky-50' : ''}`}>
                          <td className="px-3 py-2 font-medium">{r.claim_id}</td>
                          <td>{r.policy_number}</td>
                          <td>{r.hospital_id}</td>
                          <td>{r.procedure_code}</td>
                          <td className="text-right tabular-nums">{rupees(r.claim_amount)}</td>
                          <td className="text-right tabular-nums">{num(r.hybrid_score, 1)}</td>
                          <td className="px-3">{r.risk_band ? <RiskBadge band={r.risk_band} /> : <span className="text-xs text-slate-500">{scored ? 'Not scored' : 'Scoring…'}</span>}</td>
                          <td className="max-w-md py-1 pr-3 text-xs text-slate-700">{r.why && r.why.length > 0 ? <ul className="list-disc pl-4">{r.why.map((w) => <li key={w}>{w}</li>)}</ul> : <span className="text-slate-400">—</span>}</td>
                          <td>{r.limited_data ? <span className="text-xs text-amber-800" title="The policy or doctor was not found, so defaults were used">⚠ Limited</span> : <span className="text-xs text-slate-500">Full</span>}</td>
                          <td className="pr-3 text-xs">{r.status}{r.has_report && <span className="ml-1 whitespace-nowrap rounded bg-sky-100 px-1.5 py-0.5 text-sky-800" title="Open the claim to view, download or send the report">📄 Report</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pager page={page} pageSize={PAGE} total={rows.data.total} onPage={setPage} />
                <p className="text-xs text-slate-500">Click a row (or press Enter on it) to open the claim in the side panel.</p>
              </>
            )}
          </>
        )}
      </div>
    </Card>
  )
}
