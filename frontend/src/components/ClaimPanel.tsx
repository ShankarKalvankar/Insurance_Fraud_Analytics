import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, ApiError } from '../lib/api'
import { num, pct, rupees, shortDate } from '../lib/format'
import type { ClaimDetail, ClaimEvent, ClaimSummary, DocsResponse, ClaimDocument } from '../lib/types'
import AgentPanel from './AgentPanel'
import { RuleFactors, ShapBars, Timeline } from './Explain'
import { useToast } from './toastContext'
import { Badge, ErrorBox, KV, RiskBadge, Spinner } from './ui'

const BAND_TEXT: Record<string, string> = {
  High: 'High risk: a person needs to review this claim.',
  Medium: 'Medium risk: worth a look.',
  Low: 'Low risk: no strong fraud signals.',
}

const CHECK_LABEL: Record<string, { text: string; cls: string }> = {
  not_checked_mock: { text: '⚠ Not checked (mock provider)', cls: 'text-amber-800' },
  not_checked: { text: '⚠ Not checked (document reader is off)', cls: 'text-amber-800' },
  checked: { text: '✓ Read by the vision model', cls: 'text-emerald-700' },
  failed: { text: '✕ Check failed: read by hand', cls: 'text-red-700' },
  pending: { text: '… Waiting to be checked', cls: 'text-slate-600' },
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2.5 border-t border-slate-100 pt-4">
      <h3 className="eyebrow">{title}</h3>
      {children}
    </section>
  )
}

function PanelDocs({ claimId, isUpload }: { claimId: string; isUpload: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const id = encodeURIComponent(claimId)
  const docs = useQuery({ queryKey: ['claim-docs', claimId], queryFn: () => api<DocsResponse>(`/claims/${id}/documents`) })
  const [busy, setBusy] = useState(false)
  const [type, setType] = useState('Itemized bill')
  const input = useRef<HTMLInputElement>(null)

  async function add() {
    const files = Array.from(input.current?.files ?? [])
    if (!files.length) return toast('error', 'Choose at least one PDF, PNG or JPG file first')
    const fd = new FormData()
    files.forEach((f) => { fd.append('documents', f); fd.append('doc_types', type) })
    setBusy(true)
    try {
      await api(`/uploads/claims/${id}/documents`, { method: 'POST', body: fd })
      if (input.current) input.current.value = ''
      toast('ok', `${files.length} document(s) added`)
      await Promise.all(['claim-docs', 'claim-summary'].map((k) => qc.invalidateQueries({ queryKey: [k, claimId] })))
    } catch (e) {
      toast('error', e instanceof Error ? e.message : 'Upload failed')
    } finally {
      setBusy(false)
    }
  }

  if (docs.isPending) return <Spinner rows={2} text="Loading documents…" />
  if (docs.isError) return <ErrorBox error={docs.error} retry={() => docs.refetch()} />
  const d = docs.data
  return (
    <div className="space-y-2 text-sm">
      {d.notice && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-amber-900">⚠ {d.notice}</p>}
      {!d.documents.length && <p className="text-slate-500">No documents were uploaded for this claim.</p>}
      <ul className="space-y-1.5">
        {d.documents.map((x: ClaimDocument) => {
          const st = x.check_status ? CHECK_LABEL[x.check_status] : null
          const bad = x.fields.filter((f) => f.status === 'mismatch')
          return (
            <li key={x.document_id} className="rounded-lg border border-slate-200 p-2.5 transition-colors hover:border-slate-300">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span><strong>{x.doc_type}</strong> <span className="text-xs text-slate-500">{x.file_name}</span></span>
                {st && <span className={`text-xs ${st.cls}`}>{st.text}</span>}
              </div>
              {x.duplicate_of && <p className="text-xs font-medium text-red-700">Identical file to {x.duplicate_of}</p>}
              {bad.map((f) => (
                <p key={f.field_name} className="mt-1 text-xs text-red-800">✕ {f.field_name.replace(/_/g, ' ')}: {f.note ?? `read “${f.value}”, claim says “${f.expected}”`}</p>
              ))}
              {x.fields.some((f) => f.status === 'uncertain') && <p className="mt-1 text-xs text-amber-800">? Some fields were read with low confidence.</p>}
            </li>
          )
        })}
      </ul>
      {d.mismatches.length > 0 && <p className="text-xs text-red-800">{d.mismatches.length} mismatch(es) in total.</p>}
      {isUpload && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-slate-300 bg-slate-50/60 p-2.5">
          <input ref={input} type="file" multiple accept=".pdf,.png,.jpg,.jpeg" aria-label="Choose documents to add" className="max-w-full text-xs file:mr-2 file:rounded-md file:border-0 file:bg-white file:px-2 file:py-1 file:text-xs file:font-medium file:text-slate-700 file:shadow-xs file:ring-1 file:ring-slate-200" />
          <select aria-label="Document type" value={type} onChange={(e) => setType(e.target.value)} className="field px-1.5 py-1 text-xs">
            {['Itemized bill', 'Discharge summary', 'Diagnostic report', 'Other'].map((t) => <option key={t}>{t}</option>)}
          </select>
          <button onClick={add} disabled={busy} className="btn btn-primary btn-sm">{busy ? 'Adding…' : 'Add documents'}</button>
        </div>
      )}
    </div>
  )
}

/**
 * Right-side slide-in panel for one claim (warehouse, live or uploaded). Non-modal: the list behind it stays usable and
 * clicking another row swaps the claim. Esc closes it and focus goes back to the row that opened it.
 */
export default function ClaimPanel({ claimId, onClose }: { claimId: string; onClose: () => void }) {
  const ref = useRef<HTMLElement>(null)
  const [entered, setEntered] = useState(false)
  const id = encodeURIComponent(claimId)
  const d = useQuery({ queryKey: ['claim', claimId], queryFn: () => api<ClaimDetail>(`/claims/${id}`) })
  const sum = useQuery({ queryKey: ['claim-summary', claimId], queryFn: () => api<ClaimSummary>(`/claims/${id}/summary`) })
  const ev = useQuery({ queryKey: ['claim-events', claimId], queryFn: () => api<ClaimEvent[]>(`/claims/${id}/events`) })

  useEffect(() => {
    const t = requestAnimationFrame(() => setEntered(true))
    return () => cancelAnimationFrame(t)
  }, [])
  // Declared first, so it runs before the effect below moves focus: remember the row (or button) that opened the panel
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    return () => { if (prev && document.contains(prev)) prev.focus() }
  }, [])
  useEffect(() => { ref.current?.focus() }, [claimId]) // keyboard users land in the panel
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape' && !e.defaultPrevented) onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const scores = d.data?.scores
  const sev = d.data?.severity
  const claim = d.data?.claim
  const lim = d.data?.upload

  return (
    <aside
      ref={ref}
      tabIndex={-1}
      role="dialog"
      aria-label={`Claim ${claimId}`}
      className={`fixed top-0 right-0 z-30 flex h-full w-full max-w-xl flex-col border-l border-slate-200 bg-white shadow-panel outline-none transition-transform duration-300 ease-[var(--ease-out-expo)] motion-reduce:transition-none ${entered ? 'translate-x-0' : 'translate-x-full'}`}
    >
      <header className="flex items-start justify-between gap-3 border-b border-slate-200 bg-slate-50/60 px-5 py-4">
        <div className="min-w-0 space-y-1.5">
          <div className="eyebrow">Claim</div>
          <h2 className="truncate text-lg font-semibold tracking-tight text-slate-900">{claimId}</h2>
          <div className="flex flex-wrap items-center gap-1.5">
            {scores ? <RiskBadge band={scores.risk_band} /> : !d.isPending && <span className="text-sm text-slate-500">Not scored</span>}
            {d.data?.is_upload && <Badge tone="blue">Uploaded</Badge>}
            {d.data?.is_live_arrival && <Badge tone="blue">Live arrival</Badge>}
            {lim?.limited_data && <Badge tone="amber">⚠ Limited data</Badge>}
          </div>
          <Link to={`/claims/${id}`} className="link inline-block text-sm">Open the full claim page →</Link>
        </div>
        <button onClick={onClose} aria-label="Close panel" className="btn btn-secondary btn-sm gap-1.5">✕ <kbd className="rounded border border-slate-200 bg-slate-50 px-1 text-[10px] text-slate-500">Esc</kbd></button>
      </header>

      <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {d.isPending && <Spinner text="Loading claim…" rows={6} />}
        {d.isError && (
          (d.error as ApiError).status === 404
            ? <p className="rounded border border-slate-200 p-4 text-sm">Claim <strong>{claimId}</strong> was not found.</p>
            : <ErrorBox error={d.error} retry={() => d.refetch()} />
        )}
        {d.data && claim && (
          <div className="stagger space-y-4">
            {scores?.risk_band && <p className="text-sm font-medium text-slate-800" data-testid="band-text">{BAND_TEXT[scores.risk_band]}</p>}

            {lim?.limited_data && (
              <div role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                <p className="font-medium">⚠ Limited data: some inputs were not available, so documented defaults were used.</p>
                <ul className="ml-4 mt-1 list-disc text-xs">{lim.limited_reasons.map((r) => <li key={r}>{r}</li>)}</ul>
              </div>
            )}

            <section aria-label="Summary" className="space-y-3 rounded-xl border border-blue-100 bg-gradient-to-b from-blue-50/70 to-white p-4 text-sm shadow-xs">
              {sum.isPending && <Spinner rows={3} text="Writing the summary…" />}
              {sum.isError && <ErrorBox error={sum.error} retry={() => sum.refetch()} />}
              {sum.data && (
                <>
                  <p className="font-medium">{sum.data.headline}</p>
                  {d.data.why_low?.length ? (
                    <div>
                      <h3 className="eyebrow mb-1">Why it is Low</h3>
                      <ul className="ml-4 list-disc">{d.data.why_low.map((t) => <li key={t}>{t}</li>)}</ul>
                    </div>
                  ) : (
                    <div>
                      <h3 className="eyebrow mb-1">Why flagged</h3>
                      {sum.data.why_flagged.length
                        ? <ul className="ml-4 list-disc">{sum.data.why_flagged.map((t) => <li key={t}>{t}</li>)}</ul>
                        : <p className="text-slate-600">No rule factor or model driver stands out.</p>}
                    </div>
                  )}
                  <div>
                    <h3 className="eyebrow mb-1">What to check next</h3>
                    <ul className="ml-4 list-disc">{sum.data.check_next.map((t) => <li key={t}>{t}</li>)}</ul>
                  </div>
                  <p className="text-xs text-slate-600">Documents: {sum.data.documents}</p>
                  <p className="text-xs text-slate-500">
                    {sum.data.provider === 'mock' ? 'Template text from the mock provider (no real LLM).' : `Written by ${sum.data.provider}.`}
                    {sum.data.note ? ` ${sum.data.note}.` : ''} A person decides.
                  </p>
                </>
              )}
            </section>

            <Section title="Scores and amount">
              {scores ? (
                <KV items={[
                  ['Hybrid score', <strong key="h">{num(scores.hybrid_score, 1)} / 100</strong>],
                  ['Rule score', `${num(scores.rule_score)} (${scores.rule_band})`],
                  ['ML probability', `${scores.ml_prob?.toFixed(3)} (${num(scores.ml_percentile, 1)}th percentile)`],
                  ['Claimed', rupees(claim.claim_amount as number)],
                  ['Expected range', sev ? `${rupees(sev.severity_low_p10)} – ${rupees(sev.severity_high_p90)} (typical ${rupees(sev.severity_estimate)})` : null],
                  ['Claimed vs expected', sev ? `${sev.actual_vs_estimate.toFixed(2)}x` : null],
                  ['Submitted', shortDate(String(claim.submission_date ?? ''))],
                ]} />
              ) : <p className="text-sm text-slate-500">{lim && !lim.scored ? 'Scoring is still running…' : 'This claim is not scored. Only health claims have fraud scores.'}</p>}
              {scores && <p className="text-xs text-slate-500">ML probability {pct(scores.ml_prob, 1)} is a calibrated score on synthetic data, not a verdict.</p>}
            </Section>

            <Section title="Actions">
              <AgentPanel claimId={claimId} whyLow={d.data?.why_low} />
            </Section>

            <Section title="Why flagged: rule factors">
              <RuleFactors factors={d.data.rule_factors} />
            </Section>
            <Section title="Why flagged: model drivers (SHAP)">
              <ShapBars reasons={d.data.shap_reasons} />
              <p className="text-xs text-slate-500">TreeSHAP contributions in log-odds. Orange pushes the risk up, blue pushes it down.</p>
            </Section>

            <Section title="Documents">
              <PanelDocs claimId={claimId} isUpload={!!d.data.is_upload} />
            </Section>

            <Section title="Status and timeline">
              {ev.isPending ? <Spinner rows={2} text="Loading timeline…" /> : ev.isError ? <ErrorBox error={ev.error} retry={() => ev.refetch()} /> : <Timeline events={ev.data} />}
            </Section>
          </div>
        )}
      </div>
    </aside>
  )
}
