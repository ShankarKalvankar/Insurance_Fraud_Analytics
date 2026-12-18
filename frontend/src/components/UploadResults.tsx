import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, downloadFile } from '../lib/api'
import { dateTime, num, rupees } from '../lib/format'
import type { Page, UploadedRow, UploadInfo } from '../lib/types'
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
      <ol aria-label="Upload progress" className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
        {STEPS.map((s) => (
          <li key={s} aria-current={s === current ? 'step' : undefined} className={`flex items-center gap-1.5 ${done[s] ? 'text-emerald-700' : s === current ? 'font-medium text-slate-900' : 'text-slate-500'}`}>
            <span aria-hidden="true" className={`grid h-5 w-5 place-items-center rounded-full text-[11px] ring-1 ${done[s] ? 'animate-pop bg-emerald-50 ring-emerald-200' : s === current ? 'bg-blue-50 text-blue-600 ring-blue-300' : 'bg-white ring-slate-200'}`}>
              {done[s] ? '✓' : s === current ? <span className="h-2 w-2 animate-pulse rounded-full bg-blue-500" /> : '○'}
            </span>
            {s}
            {note[s] && <span className="text-xs font-normal text-slate-500">({note[s]})</span>}
          </li>
        ))}
      </ol>
      <div role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={STEPS.length} aria-valuenow={finished} className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100">
        <div className={`h-1.5 rounded-full transition-[width] duration-700 ease-[var(--ease-out-expo)] ${u.status === 'failed' ? 'bg-red-500' : 'bg-gradient-to-r from-emerald-500 to-emerald-400'}`} style={{ width: `${(finished / STEPS.length) * 100}%` }} />
      </div>
    </div>
  )
}

export function Counts({ u }: { u: UploadInfo }) {
  const chip = 'rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700 ring-1 ring-inset ring-slate-200/70'
  return (
    <div className="flex flex-wrap gap-2">
      <span className={chip}>{u.rows_total} row{u.rows_total === 1 ? '' : 's'}</span>
      <span className={`${chip} bg-emerald-50 text-emerald-800 ring-emerald-200`}>✓ {u.rows_accepted} accepted</span>
      <span className={`${chip} ${u.rows_rejected ? 'bg-red-50 text-red-800 ring-red-200' : ''}`}>{u.rows_rejected ? '✕ ' : ''}{u.rows_rejected} rejected</span>
      <span className={`${chip} bg-red-50 text-red-700 ring-red-200`}>▲ {u.high} High</span>
      <span className={`${chip} bg-amber-50 text-amber-800 ring-amber-200`}>◆ {u.medium} Medium</span>
      <span className={`${chip} bg-emerald-50 text-emerald-700 ring-emerald-200`}>● {u.low} Low</span>
      {u.limited_data > 0 && <span className={`${chip} bg-amber-50 text-amber-900 ring-amber-200`}>⚠ {u.limited_data} limited data</span>}
    </div>
  )
}

function Errors({ u }: { u: UploadInfo }) {
  const toast = useToast()
  const errs = u.errors ?? []
  if (!u.errors_total) return null
  const get = () => downloadFile(`/uploads/${u.upload_id}/rejected`, `${u.upload_id}_rejected_rows.csv`).catch((e) => toast('error', e.message))
  return (
    <div role="alert" className="animate-fade-in space-y-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
      <p className="font-medium">
        {u.rows_rejected} row{u.rows_rejected === 1 ? ' was' : 's were'} rejected ({u.errors_total} problem{u.errors_total === 1 ? '' : 's'}).
        {u.rows_accepted > 0 && ' The valid rows were accepted and are already saved.'}
      </p>
      <div className="max-h-56 overflow-auto rounded-lg border border-red-200 bg-white">
        <table className="w-full text-left text-xs text-slate-800">
          <thead className="sticky top-0 bg-red-100 uppercase"><tr><th className="px-2 py-1">Row</th><th className="px-2">Column</th><th className="px-2">Reason</th></tr></thead>
          <tbody>{errs.slice(0, 200).map((e, i) => (
            <tr key={`${e.row}-${e.column}-${i}`} className="border-t border-red-100"><td className="px-2 py-1 tabular-nums">{e.row}</td><td className="px-2">{e.column}</td><td className="px-2">{e.reason}</td></tr>
          ))}</tbody>
        </table>
      </div>
      {u.errors_total > errs.length && <p className="text-xs">Showing {errs.length} of {u.errors_total} problems.</p>}
      <p>
        Fix the rejected rows and upload them again: <button onClick={get} className="font-semibold underline underline-offset-2 hover:no-underline">download the rejected rows (CSV)</button> (it lists the reasons; fix the cells, keep the columns, and upload that file).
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
      <div className="space-y-4">
        <Stepper u={u} />
        <Counts u={u} />
        {u.status === 'failed' && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">{u.detail}</p>}
        {u.detail && u.status !== 'failed' && <p className="text-xs text-slate-600">{u.detail}</p>}
        <Errors u={u} />
        {u.rows_accepted === 0 && u.errors_total === 0 && <Empty title="No claims in this upload." />}
        {u.rows_accepted > 0 && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div role="group" aria-label="Risk filter" className="flex items-center gap-1.5 text-xs">
                <span className="eyebrow mr-1">Risk</span>
                {['', 'High', 'Medium', 'Low'].map((b) => (
                  <button key={b || 'all'} aria-pressed={band === b} onClick={() => { setBand(b); setPage(1) }}
                    className={`rounded-full border px-2.5 py-0.5 font-medium transition-all duration-150 active:scale-95 ${band === b ? 'border-blue-300 bg-blue-50 text-blue-700 shadow-xs' : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900'}`}>{b || 'All'}</button>
                ))}
              </div>
              <button onClick={exportIt} className="btn btn-secondary btn-sm">Download results (CSV)</button>
            </div>
            {rows.isError && <ErrorBox error={rows.error} retry={() => rows.refetch()} />}
            {rows.isPending && <Spinner rows={3} text="Loading claims…" />}
            {rows.data && rows.data.items.length === 0 && <Empty title="No claims match this filter." />}
            {rows.data && rows.data.items.length > 0 && (
              <>
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="data-table">
                    <thead>
                      <tr><th>Claim</th><th>Policy</th><th>Hospital</th><th>Procedure</th><th className="text-right">Amount</th><th className="text-right">Hybrid</th><th>Risk</th><th title="High/Medium: why it was flagged. Low: why it is Low.">Why this band</th><th>Data</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                      {rows.data.items.map((r) => (
                        <tr key={r.claim_id} tabIndex={0} aria-selected={selected === r.claim_id}
                          onClick={() => onOpen(r.claim_id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpen(r.claim_id) } }}
                          className={`cursor-pointer align-top focus:bg-blue-50/60 focus:outline-none ${selected === r.claim_id ? 'bg-blue-50 shadow-[inset_3px_0_0_var(--color-brand-600)]' : ''}`}>
                          <td className="font-medium text-slate-900">{r.claim_id}</td>
                          <td>{r.policy_number}</td>
                          <td>{r.hospital_id}</td>
                          <td>{r.procedure_code}</td>
                          <td className="text-right tabular-nums">{rupees(r.claim_amount)}</td>
                          <td className="text-right tabular-nums">{num(r.hybrid_score, 1)}</td>
                          <td>{r.risk_band ? <RiskBadge band={r.risk_band} /> : <span className="text-xs text-slate-500">{scored ? 'Not scored' : 'Scoring…'}</span>}</td>
                          <td className="max-w-md text-xs text-slate-600">{r.why && r.why.length > 0 ? <ul className="list-disc space-y-0.5 pl-4 marker:text-slate-400">{r.why.map((w) => <li key={w}>{w}</li>)}</ul> : <span className="text-slate-400">—</span>}</td>
                          <td>{r.limited_data ? <span className="text-xs text-amber-800" title="The policy or doctor was not found, so defaults were used">⚠ Limited</span> : <span className="text-xs text-slate-500">Full</span>}</td>
                          <td className="text-xs whitespace-nowrap text-slate-700">{r.status}{r.has_report && <span className="ml-1.5 rounded-md bg-blue-50 px-1.5 py-0.5 font-medium text-blue-700 ring-1 ring-blue-200 ring-inset" title="Open the claim to view, download or send the report">📄 Report</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pager page={page} pageSize={PAGE} total={rows.data.total} onPage={setPage} />
                <p className="text-xs text-slate-500">Click a row (or press Enter on it) to open the claim: its summary, why it got its band, the investigation and the report.</p>
              </>
            )}
          </>
        )}
      </div>
    </Card>
  )
}
