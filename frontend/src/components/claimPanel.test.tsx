import { useState } from 'react'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '../lib/api'
import { jsonRes, mockFetch, renderApp, sse, sseRes } from '../test-utils'
import ClaimPanel from './ClaimPanel'

const step = (id: number, node: string, status = 'ok', summary = `${node} done`) => ({
  id, node, status, started_at: '2026-12-14T10:00:00', finished_at: '2026-12-14T10:00:01', summary, tokens: null, cost: null,
})

const detail = (over: Record<string, unknown> = {}) => ({
  claim: { claim_id: 'UPL-1', claim_amount: 850200, submission_date: '2026-12-18', claim_status: 'Submitted' },
  is_live_arrival: false, is_upload: true,
  policy: null, customer: null, hospital: null, procedure_norm: { norm_amount: 320000, typical_los_days: 4 },
  scores: { rule_score: 60, rule_band: 'High', ml_prob: 0.159, ml_percentile: 97.7, hybrid_score: 97.7, risk_band: 'High', flagged: true, isolation_score: 0.5, model_version: 'v1', scored_at: '2026-12-15T09:00:00' },
  rule_factors: [{ factor: 'AMOUNT_VS_NORM', detail: 'Claim 850,200 is 2.66x the procedure norm of 320,000', points: 40 }],
  shap_reasons: [{ feature: 'amount_to_norm_ratio', value: 2.66, contribution: 0.8, text: 'Amount is 2.66x the procedure norm: +0.80' }],
  severity: { severity_estimate: 400000, severity_low_p10: 250000, severity_high_p90: 640000, actual_vs_estimate: 2.13 },
  cohort: null, alerts: [],
  upload: { upload_id: 'UPL-A', row_number: 3, file_name: 'x.csv', limited_data: true, limited_reasons: ['Policy NEW-1 is not in the warehouse, so there is no claim history for it.'], scored: true },
  ...over,
})
const summary = {
  headline: 'High risk: hybrid score 97.7 of 100; 1 rule factor(s) fired.',
  why_flagged: ['Claim 850,200 is 2.66x the procedure norm of 320,000 (+40 rule points)'],
  check_next: ['Compare each line of the itemized bill with the usual cost of this procedure'],
  expected_range: 'Expected amount about 400,000', limited_data: [], documents: '1 document(s) uploaded, not checked (mock provider).',
  provider: 'mock', note: null, generated_at: '2026-12-15T09:00:00',
}
const docs = {
  claim_id: 'UPL-1', not_checked: true,
  notice: 'Documents uploaded, not checked (mock provider). Set LLM_PROVIDER to a vision-capable provider to read them.',
  documents: [{ document_id: 'UDOC-1', doc_type: 'Itemized bill', file_name: 'bill.pdf', mime_type: 'application/pdf', uploaded_at: '2026-12-15T09:00:00', uploaded_by: 'analyst', url: '/api/documents/UDOC-1/file', file_exists: true, duplicate_of: null, fields: [], check_status: 'not_checked_mock' }],
  mismatches: [], summary: { documents: 1, fields: 0, mismatches: 0, uncertain: 0, duplicates: 0 },
}
const events = [
  { event_id: 'e1', status: 'Uploaded', event_ts: '2026-12-15T09:00:00', approved_amount: null, source_system: 'upload' },
  { event_id: 'e3', status: 'Scored', event_ts: '2026-12-15T09:00:02', approved_amount: null, source_system: 'model' },
]

function routes(over: { detail?: () => unknown; runs?: () => unknown } = {}) {
  return [
    ['GET', /\/api\/claims\/UPL-1$/, over.detail ?? (() => detail())],
    ['GET', /\/api\/claims\/UPL-1\/summary/, () => summary],
    ['GET', /\/api\/claims\/UPL-1\/documents/, () => docs],
    ['GET', /\/api\/claims\/UPL-1\/events/, () => events],
    ['GET', /\/api\/runs\?claim_id=UPL-1/, over.runs ?? (() => ({ items: [], total: 0 }))],
  ] as Parameters<typeof mockFetch>[0]
}

beforeEach(() => { vi.unstubAllGlobals(); setToken('T0K') })

describe('claim side panel', () => {
  it('shows the band as shape and text, scores, summary, why flagged, documents, timeline and the full-page link', async () => {
    mockFetch(routes())
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    const panel = await screen.findByRole('dialog', { name: 'Claim UPL-1' })
    // band: shape + word + a sentence, never colour alone
    expect(await within(panel).findByText(/▲/)).toBeInTheDocument()
    expect(within(panel).getAllByText(/High/).length).toBeGreaterThan(0)
    expect(await within(panel).findByTestId('band-text')).toHaveTextContent('High risk: a person needs to review this claim.')
    // summary: why flagged + what to check next, and who wrote it
    const sum = await within(panel).findByRole('region', { name: 'Summary' })
    expect(await within(sum).findByText(/Why flagged/i)).toBeInTheDocument()
    expect(within(sum).getByText(/What to check next/i)).toBeInTheDocument()
    expect(within(sum).getByText(/Compare each line of the itemized bill/)).toBeInTheDocument()
    expect(within(sum).getByText(/not checked \(mock provider\)/)).toBeInTheDocument()
    expect(within(sum).getByText(/Template text from the mock provider/)).toBeInTheDocument()
    // limited data is visible, with its reason
    expect(within(panel).getByText(/Limited data: some inputs were not available/)).toBeInTheDocument()
    expect(within(panel).getByText(/Policy NEW-1 is not in the warehouse/)).toBeInTheDocument()
    // scores and expected range vs claimed
    expect(await within(panel).findByText('2.13x')).toBeInTheDocument()
    expect(within(panel).getByText(/₹2,50,000 – ₹6,40,000/)).toBeInTheDocument()
    // rule + SHAP factors, documents, timeline
    expect(within(panel).getByText('Claim 850,200 is 2.66x the procedure norm of 320,000')).toBeInTheDocument()
    expect(within(panel).getByText('Amount is 2.66x the procedure norm: +0.80')).toBeInTheDocument()
    expect(await within(panel).findByText(/Documents uploaded, not checked \(mock provider\)\. Set LLM_PROVIDER/)).toBeInTheDocument()
    expect(within(panel).getByText('⚠ Not checked (mock provider)')).toBeInTheDocument()
    expect(await within(panel).findByText('Scored')).toBeInTheDocument()
    expect(within(panel).getByRole('link', { name: /Open the full claim page/ })).toHaveAttribute('href', '/claims/UPL-1')
  })

  it('closes with Esc and with the button, and gives focus back to what opened it', async () => {
    mockFetch(routes())
    function Harness() {
      const [open, setOpen] = useState(false)
      return (<><button onClick={() => setOpen(true)}>open row</button>{open && <ClaimPanel claimId="UPL-1" onClose={() => setOpen(false)} />}</>)
    }
    renderApp(<Harness />)
    const opener = screen.getByRole('button', { name: 'open row' })
    opener.focus()
    await userEvent.click(opener)
    const panel = await screen.findByRole('dialog', { name: 'Claim UPL-1' })
    await waitFor(() => expect(panel).toHaveFocus())  // keyboard users land inside the panel
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(opener).toHaveFocus()
    await userEvent.click(opener)
    await userEvent.click(await screen.findByRole('button', { name: 'Close panel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('a Low claim shows why it is Low in its summary, and no Investigate button', async () => {
    const low = ['Hybrid score 60.0 is below the Medium cut-off 88.8', 'No rule factor fired']
    mockFetch(routes({ detail: () => detail({ scores: { ...detail().scores, hybrid_score: 60, risk_band: 'Low', flagged: false }, why_low: low }) }))
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    const sec = await screen.findByRole('region', { name: 'Summary' })
    expect(await within(sec).findByText('Why it is Low')).toBeInTheDocument()
    expect(within(sec).getByText('Hybrid score 60.0 is below the Medium cut-off 88.8')).toBeInTheDocument()
    expect(within(sec).queryByText('Why flagged')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Investigate/ })).not.toBeInTheDocument()
    expect(screen.getByTestId('why-low')).toBeInTheDocument()
  })

  it('has loading, error (with retry) and not-found states', async () => {
    let fail = true
    let release!: () => void
    const held = new Promise<void>((r) => { release = r })  // hold the first answer so the loading state is always seen
    mockFetch(routes({ detail: async () => { await held; return fail ? jsonRes({ detail: 'Database not built' }, 503) : detail() } }))
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    expect(await screen.findByText('Loading claim…')).toBeInTheDocument()
    release()
    expect(await screen.findByText(/Database not built/)).toBeInTheDocument()
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('band-text')).toBeInTheDocument()
  })
  it('says so when the claim does not exist', async () => {
    mockFetch(routes({ detail: () => jsonRes({ detail: 'Claim not found' }, 404) }))
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    expect(await screen.findByText(/was not found/)).toBeInTheDocument()
  })

  it('has no limited-data banner and no document upload for a warehouse claim', async () => {
    mockFetch(routes({ detail: () => detail({ is_upload: false, upload: undefined }) }))
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    await screen.findByTestId('band-text')
    expect(screen.queryByText(/Limited data/)).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Choose documents to add')).not.toBeInTheDocument()
  })

  it('Investigate starts a run; the decision needs a comment; Override needs an action', async () => {
    let started = false
    const verdict = { risk: 'high', confidence: 0.9, reasons: ['r'], evidence: ['score:hybrid'], recommended_action: 'hold', summary: 'High risk. Hold.' }
    const calls = mockFetch([
      ...routes({ runs: () => ({ items: started ? [{ run_id: 'RUN-9', status: 'waiting_for_approval' }] : [], total: started ? 1 : 0 }) }),
      ['POST', /\/claims\/UPL-1\/investigate/, () => { started = true; return { run_id: 'RUN-9', status: 'running' } }],
      ['GET', /\/stream/, () => sseRes([sse('step', step(5, 'approve', 'waiting_for_approval', 'needs approval'), 5), sse('waiting_for_approval', {})])],
      ['GET', /\/api\/runs\/RUN-9$/, () => ({ run_id: 'RUN-9', claim_id: 'UPL-1', status: 'waiting_for_approval', started_at: '2026-12-14T10:00:00', finished_at: null, verdict, report: null, steps: [step(5, 'approve', 'waiting_for_approval', 'needs approval')], decisions: [], evidence: { 'score:hybrid': 'Hybrid 97.7' }, state: {} })],
      ['POST', /\/decision/, () => ({ run_id: 'RUN-9', status: 'running' })],
    ])
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Investigate' }))
    expect(calls.some((c) => c.method === 'POST' && /claims\/UPL-1\/investigate/.test(c.url))).toBe(true)
    const form = await screen.findByRole('form', { name: 'Your decision' })
    const submit = within(form).getByRole('button', { name: 'Submit decision' })
    expect(within(form).getByLabelText(/Approve/)).toBeInTheDocument()
    expect(within(form).getByLabelText(/Reject/)).toBeInTheDocument()
    expect(within(form).getByLabelText(/Override/)).toBeInTheDocument()
    expect(submit).toBeDisabled()  // no comment yet
    await userEvent.click(within(form).getByLabelText(/Override/))
    await userEvent.type(within(form).getByLabelText(/Comment/), 'seen it')
    expect(within(form).getByLabelText('Action')).toBeInTheDocument()
    await userEvent.click(within(form).getByLabelText(/Reject/))
    expect(submit).toBeEnabled()
    await userEvent.click(submit)
    await waitFor(() => expect(calls.find((c) => c.method === 'POST' && /decision/.test(c.url))?.body).toEqual({ decision: 'reject', comment: 'seen it', override_action: null }))
  })

  it('adds documents to an uploaded claim', async () => {
    const calls = mockFetch([...routes(), ['POST', /\/uploads\/claims\/UPL-1\/documents/, () => ({ claim_id: 'UPL-1', added: ['UDOC-2'] })]])
    renderApp(<ClaimPanel claimId="UPL-1" onClose={() => {}} />)
    const pick = await screen.findByLabelText('Choose documents to add')
    await userEvent.click(screen.getByRole('button', { name: 'Add documents' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)  // nothing chosen: no request
    await userEvent.upload(pick, new File(['%PDF-1.4'], 'bill2.pdf', { type: 'application/pdf' }))
    await userEvent.selectOptions(screen.getByLabelText('Document type'), 'Discharge summary')
    await userEvent.click(screen.getByRole('button', { name: 'Add documents' }))
    const post = await waitFor(() => { const c = calls.find((x) => x.method === 'POST'); expect(c).toBeTruthy(); return c! })
    const fd = post.body as FormData
    expect((fd.getAll('documents')[0] as File).name).toBe('bill2.pdf')
    expect(fd.getAll('doc_types')).toEqual(['Discharge summary'])
    expect(new Headers(post.init?.headers).has('Content-Type')).toBe(false)  // the browser sets the multipart boundary itself
  })
})
