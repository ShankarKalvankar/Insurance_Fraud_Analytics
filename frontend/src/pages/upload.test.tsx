import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '../lib/api'
import { jsonRes, mockFetch, renderApp } from '../test-utils'
import Upload from './Upload'

const col = (name: string, required: boolean, type = 'text', example = 'x') => ({ name, required, type, description: `${name} help`, example })
const schema = {
  columns: [col('claim_id', false), col('policy_number', true), col('hospital_id', true), col('admission_date', true, 'date'), col('claim_amount', true, 'amount', '850200')],
  limits: { spreadsheet_mb: 5, document_mb: 10, rows: 5000, documents_per_claim: 5 },
  document_types: ['Itemized bill', 'Discharge summary', 'Diagnostic report', 'Other'],
  spreadsheet_formats: ['.csv', '.xlsx'], document_formats: ['pdf', 'png', 'jpg'],
  defaults_for_unknown_policy: { policy_tenure_days: 1727, age_years: 51, sum_insured: 500000, source: 'median' },
}
const upload = (over = {}) => ({
  upload_id: 'UPL-A', kind: 'batch', file_name: 'claims.csv', status: 'scored', stage: 'Scored', detail: null, created_at: '2026-12-15T09:00:00', created_by: 'analyst',
  rows_total: 9, rows_accepted: 7, rows_rejected: 2, errors_total: 2,
  errors: [{ row: 3, column: 'admission_date', reason: 'use the format YYYY-MM-DD' }, { row: 6, column: 'hospital_id', reason: 'unknown hospital (valid: H01, H02)' }],
  scored: 7, limited_data: 1, high: 2, medium: 1, low: 4, investigated: 0, decided: 0,
  progress: { uploaded: true, validated: true, scored: true, investigated: 0, decided: 0, total: 7 }, ...over,
})
const rows = [
  { claim_id: 'UPL-1', upload_id: 'UPL-A', row_number: 3, policy_number: 'DEMO-HS-006981', hospital_id: 'H05', procedure_code: 'PROC-CARD-PTCA1', claim_amount: 850200, submission_date: '2026-12-18', rule_score: 60, ml_prob: 0.16, hybrid_score: 97.7, risk_band: 'High', limited_data: false, why: ['Same policy and procedure claimed within 14 days: +3.42'], status: 'Scored', run_id: null, run_status: null },
  { claim_id: 'UPL-2', upload_id: 'UPL-A', row_number: 4, policy_number: 'NEW-1', hospital_id: 'H02', procedure_code: 'PROC-GEN-APPX', claim_amount: 142000, submission_date: '2026-12-14', rule_score: 0, ml_prob: 0.01, hybrid_score: 60.0, risk_band: 'Low', limited_data: true, why: ['Hybrid score 60.0 is below the Medium cut-off 88.8', 'No rule factor fired'], status: 'Scored', run_id: null, run_status: null },
]
const panelRoutes = (id: string): Parameters<typeof mockFetch>[0] => [
  ['GET', new RegExp(`/api/claims/${id}$`), () => ({
    claim: { claim_id: id, claim_amount: 850200, submission_date: '2026-12-18' }, is_live_arrival: false, is_upload: true, policy: null, customer: null, hospital: null, procedure_norm: null,
    scores: { rule_score: 60, rule_band: 'High', ml_prob: 0.16, ml_percentile: 97.7, hybrid_score: 97.7, risk_band: 'High', flagged: true, isolation_score: 0.5, model_version: 'v1', scored_at: '2026-12-15T09:00:00' },
    rule_factors: [], shap_reasons: [], severity: null, cohort: null, alerts: [], upload: { upload_id: 'UPL-A', row_number: 3, file_name: 'claims.csv', limited_data: false, limited_reasons: [], scored: true },
  })],
  ['GET', new RegExp(`/api/claims/${id}/summary`), () => ({ headline: 'High risk', why_flagged: ['reason one'], check_next: ['check one'], expected_range: null, limited_data: [], documents: 'No documents uploaded.', provider: 'mock', note: null, generated_at: '' })],
  ['GET', new RegExp(`/api/claims/${id}/documents`), () => ({ claim_id: id, documents: [], mismatches: [], summary: { documents: 0, fields: 0, mismatches: 0, uncertain: 0, duplicates: 0 } })],
  ['GET', new RegExp(`/api/claims/${id}/events`), () => []],
  ['GET', new RegExp(`/api/runs\\?claim_id=${id}`), () => ({ items: [], total: 0 })],
]
const summary = (over = {}) => ({
  upload_id: 'UPL-A', text: '7 claim(s) scored: 2 High, 1 Medium, 4 Low. 3 claim(s) are worth a person\'s review first. A High or Medium band means \'look at this first\', not that the claim is fraud: a person decides.',
  scored: 7, not_scored: 0, by_band: { High: 2, Medium: 1, Low: 4 }, flagged_claims: 3, flagged_amount: 1500000, limited_data: 1, rejected_rows: 2,
  top_reasons: [{ reason: 'Same policy and procedure claimed within 14 days', claims: 2 }, { reason: 'Policy is very new', claims: 1 }],
  top_claims: [{ claim_id: 'UPL-1', risk_band: 'High', hybrid_score: 97.7, claim_amount: 850200, why: ['Same policy and procedure claimed within 14 days: +3.42', 'Claim 850,200 is 2.70x the procedure norm'] }], ...over,
})
const summaryRoute: Parameters<typeof mockFetch>[0][number] = ['GET', /\/api\/uploads\/UPL-A\/summary/, () => summary()]
const base = (): Parameters<typeof mockFetch>[0] => [
  ['GET', /\/api\/uploads\/schema/, () => schema],
  ['GET', /\/api\/uploads\?page_size/, () => ({ items: [], total: 0 })],
]

beforeEach(() => {
  vi.unstubAllGlobals()
  setToken('T0K')
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
})

describe('Upload page: batch', () => {
  it('offers the template and the samples, downloaded with the login token', async () => {
    const calls = mockFetch([...base(), ['GET', /\/api\/uploads\/(template|sample)/, () => new Response('claim_id\n', { status: 200 })]])
    renderApp(<Upload />)
    await userEvent.click(await screen.findByRole('button', { name: 'Template (CSV)' }))
    await userEvent.click(screen.getByRole('button', { name: 'Template (Excel)' }))
    await userEvent.click(screen.getByRole('button', { name: 'Sample file' }))
    await userEvent.click(screen.getByRole('button', { name: 'Sample with mistakes' }))
    await waitFor(() => expect(calls.filter((c) => /template|sample/.test(c.url))).toHaveLength(4))
    expect(calls.map((c) => c.url)).toEqual(expect.arrayContaining(['/api/uploads/template?format=csv', '/api/uploads/template?format=xlsx', '/api/uploads/sample?kind=valid', '/api/uploads/sample?kind=errors']))
    expect(new Headers(calls.find((c) => /template\?format=csv/.test(c.url))!.init?.headers).get('Authorization')).toBe('Bearer T0K')
  })

  it('uploads a file, shows progress, counts, row errors and the scored claims, and opens a claim in the side panel', async () => {
    const calls = mockFetch([
      ...base(), ...panelRoutes('UPL-1'),
      ['POST', /\/api\/uploads\/batch/, () => upload()],
      ['GET', /\/api\/uploads\/UPL-A$/, () => upload()],
      summaryRoute,
      ['GET', /\/api\/uploads\/UPL-A\/claims/, () => ({ items: rows, total: 2, page: 1, page_size: 50, pages: 1 })],
      ['GET', /\/api\/uploads\/UPL-A\/rejected/, () => new Response('row\n', { status: 200 })],
    ])
    renderApp(<Upload />)
    const submit = await screen.findByRole('button', { name: 'Upload and score' })
    expect(submit).toBeDisabled()  // no file yet
    await userEvent.upload(screen.getByLabelText(/Spreadsheet/), new File(['a,b\n'], 'claims.csv', { type: 'text/csv' }))
    await userEvent.click(submit)
    const post = await waitFor(() => { const c = calls.find((x) => x.method === 'POST'); expect(c).toBeTruthy(); return c! })
    expect((post.body as FormData).get('file')).toBeInstanceOf(File)
    expect(new Headers(post.init?.headers).has('Content-Type')).toBe(false)

    // progress + counts
    const steps = await screen.findByRole('list', { name: 'Upload progress' })
    expect(within(steps).getByText(/Scored/)).toBeInTheDocument()
    expect(within(steps).getByText('(7 claims)')).toBeInTheDocument()
    expect(screen.getByText('✓ 7 accepted')).toBeInTheDocument()
    expect(screen.getByText('✕ 2 rejected')).toBeInTheDocument()
    expect(screen.getByText('▲ 2 High')).toBeInTheDocument()
    expect(screen.getByText('◆ 1 Medium')).toBeInTheDocument()
    expect(screen.getByText('● 4 Low')).toBeInTheDocument()
    expect(screen.getByText('⚠ 1 limited data')).toBeInTheDocument()
    // row-level errors: row, column, reason; and the way to fix them
    const err = screen.getByRole('alert', { name: '' })
    expect(within(err).getByText('use the format YYYY-MM-DD')).toBeInTheDocument()
    expect(within(err).getByText('admission_date')).toBeInTheDocument()
    expect(within(err).getByText('unknown hospital (valid: H01, H02)')).toBeInTheDocument()
    expect(within(err).getByText(/The valid rows were accepted and are already saved/)).toBeInTheDocument()
    await userEvent.click(within(err).getByRole('button', { name: /download the rejected rows/ }))
    await waitFor(() => expect(calls.some((c) => /UPL-A\/rejected/.test(c.url))).toBe(true))

    // results table: click opens the panel without leaving the page
    const row = (await screen.findByRole('cell', { name: 'UPL-1' })).closest('tr')!
    expect(within(row).getByText('▲')).toBeInTheDocument()
    expect(within(screen.getByText('UPL-2').closest('tr')!).getByText(/Limited/)).toBeInTheDocument()
    await userEvent.click(row)
    const panel = await screen.findByRole('dialog', { name: 'Claim UPL-1' })
    expect(await within(panel).findByText('reason one')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Upload claims' })).toBeInTheDocument()  // still on the page
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(row).toHaveFocus()
    // the keyboard opens it too
    await userEvent.keyboard('{Enter}')
    expect(await screen.findByRole('dialog', { name: 'Claim UPL-1' })).toBeInTheDocument()
  })

  it('filters by risk band', async () => {
    const calls = mockFetch([...base(), ['POST', /\/api\/uploads\/batch/, () => upload()], ['GET', /\/api\/uploads\/UPL-A$/, () => upload()],
      ['GET', /\/api\/uploads\/UPL-A\/claims/, () => ({ items: rows, total: 2, page: 1, page_size: 50, pages: 1 })]])
    renderApp(<Upload />)
    await userEvent.upload(await screen.findByLabelText(/Spreadsheet/), new File(['a'], 'c.csv'))
    await userEvent.click(screen.getByRole('button', { name: 'Upload and score' }))
    await screen.findByRole('cell', { name: 'UPL-1' })
    await userEvent.click(within(screen.getByRole('group', { name: 'Risk filter' })).getByRole('button', { name: 'High' }))
    await waitFor(() => expect(calls.some((c) => /claims\?page=1&page_size=50&risk_band=High/.test(c.url))).toBe(true))
  })

  it('refuses too-big files before sending, and shows why the server refused one', async () => {
    const calls = mockFetch([...base(), ['POST', /\/api\/uploads\/batch/, () => jsonRes({ detail: 'The file is named .csv but its content is not text' }, 415)]])
    renderApp(<Upload />)
    const pick = await screen.findByLabelText(/Spreadsheet/)
    const big = new File(['x'], 'big.csv')
    Object.defineProperty(big, 'size', { value: 6 * 1024 * 1024 })
    await userEvent.upload(pick, big)
    await userEvent.click(screen.getByRole('button', { name: 'Upload and score' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/6\.\d MB; the limit is 5 MB/)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
    await userEvent.upload(pick, new File(['MZ'], 'fake.csv'))
    await userEvent.click(screen.getByRole('button', { name: 'Upload and score' }))
    expect(await screen.findByText(/The file was not accepted: The file is named \.csv but its content is not text/)).toBeInTheDocument()
  })

  it('shows a failed scoring run as an error, and a scoring upload as in progress', async () => {
    let n = 0
    mockFetch([...base(), ['POST', /\/api\/uploads\/batch/, () => upload({ status: 'validated', stage: 'Validated', scored: 0, progress: { uploaded: true, validated: true, scored: false, investigated: 0, decided: 0, total: 7 } })],
      ['GET', /\/api\/uploads\/UPL-A$/, () => (++n < 2 ? upload({ status: 'validated', stage: 'Validated', scored: 0, progress: { uploaded: true, validated: true, scored: false, investigated: 0, decided: 0, total: 7 } })
        : upload({ status: 'failed', stage: 'Failed', detail: 'Scoring failed: ValueError: boom' }))],
      ['GET', /\/api\/uploads\/UPL-A\/claims/, () => ({ items: [], total: 0, page: 1, page_size: 50, pages: 0 })]])
    renderApp(<Upload />)
    await userEvent.upload(await screen.findByLabelText(/Spreadsheet/), new File(['a'], 'c.csv'))
    await userEvent.click(screen.getByRole('button', { name: 'Upload and score' }))
    expect(await screen.findByText('(Scoring…)')).toBeInTheDocument()
    expect(await screen.findByText('Scoring failed: ValueError: boom', {}, { timeout: 4000 })).toBeInTheDocument()
  })
})

describe('Upload page: single claim', () => {
  async function openSingle() {
    renderApp(<Upload />)
    await userEvent.click(await screen.findByRole('tab', { name: 'Single claim' }))
  }

  it('checks required fields, shows server field errors next to the field, then submits with documents', async () => {
    let attempt = 0
    const calls = mockFetch([
      ...base(), ...panelRoutes('UPC-9'),
      ['POST', /\/api\/uploads\/claims$/, () => (++attempt === 1
        ? jsonRes({ detail: 'Fix hospital_id: unknown hospital', errors: [{ row: 1, column: 'hospital_id', reason: 'unknown hospital (valid: H01, H02)' }] }, 422)
        : upload({ upload_id: 'UPL-S', kind: 'single', file_name: null, claim_id: 'UPC-9', rows_total: 1, rows_accepted: 1, rows_rejected: 0, errors: [], errors_total: 0 }))],
      ['GET', /\/api\/uploads\/UPL-S$/, () => upload({ upload_id: 'UPL-S', kind: 'single', file_name: null, rows_total: 1, rows_accepted: 1, rows_rejected: 0, errors: [], errors_total: 0 })],
      ['GET', /\/api\/uploads\/UPL-S\/claims/, () => ({ items: [], total: 0, page: 1, page_size: 50, pages: 0 })],
    ])
    await openSingle()
    await userEvent.click(screen.getByRole('button', { name: 'Submit claim' }))
    expect(await screen.findByText('Fill in: policy_number, hospital_id, admission_date, claim_amount')).toBeInTheDocument()
    expect(screen.getAllByText('✕ required value is missing')).toHaveLength(4)  // and each empty field says so itself
    expect(calls.some((c) => c.method === 'POST')).toBe(false)

    await userEvent.type(screen.getByLabelText(/policy number/i), 'DEMO-HS-006981')
    await userEvent.type(screen.getByLabelText(/hospital id/i), 'H99')
    fireEvent.change(screen.getByLabelText(/admission date/i), { target: { value: '2026-12-13' } })
    await userEvent.type(screen.getByLabelText(/claim amount/i), '850200')
    await userEvent.upload(screen.getByLabelText('Documents'), [new File(['%PDF-1.4'], 'bill.pdf', { type: 'application/pdf' }), new File(['x'], 'ds.png', { type: 'image/png' })])
    await userEvent.selectOptions(screen.getByLabelText('Type of bill.pdf'), 'Itemized bill')
    await userEvent.selectOptions(screen.getByLabelText('Type of ds.png'), 'Discharge summary')
    await userEvent.click(screen.getByRole('button', { name: 'Submit claim' }))
    expect(await screen.findByText('✕ unknown hospital (valid: H01, H02)')).toBeInTheDocument()  // under the field
    expect(screen.getByLabelText(/hospital id/i)).toHaveAttribute('aria-invalid', 'true')

    await userEvent.clear(screen.getByLabelText(/hospital id/i))
    await userEvent.type(screen.getByLabelText(/hospital id/i), 'H05')
    await userEvent.click(screen.getByRole('button', { name: 'Submit claim' }))
    const posts = calls.filter((c) => c.method === 'POST' && /uploads\/claims$/.test(c.url))
    await waitFor(() => expect(calls.filter((c) => c.method === 'POST' && /uploads\/claims$/.test(c.url))).toHaveLength(2))
    const fd = posts[0].body as FormData
    expect(fd.get('policy_number')).toBe('DEMO-HS-006981')
    expect(fd.get('admission_date')).toBe('2026-12-13')
    expect(fd.getAll('documents').map((f) => (f as File).name)).toEqual(['bill.pdf', 'ds.png'])
    expect(fd.getAll('doc_types')).toEqual(['Itemized bill', 'Discharge summary'])
    // success: the new claim opens in the side panel
    expect(await screen.findByRole('dialog', { name: 'Claim UPC-9' })).toBeInTheDocument()
  })

  it('limits the documents on the client too', async () => {
    mockFetch(base())
    await openSingle()
    const big = new File(['x'], 'huge.pdf')
    Object.defineProperty(big, 'size', { value: 11 * 1024 * 1024 })
    await userEvent.upload(screen.getByLabelText('Documents'), big)
    expect(await screen.findByRole('alert')).toHaveTextContent('huge.pdf is larger than 10 MB')
    expect(screen.queryByLabelText('Type of huge.pdf')).not.toBeInTheDocument()
  })
})

describe('Upload page: history', () => {
  it('lists past uploads with counts and loads one when selected', async () => {
    mockFetch([
      ['GET', /\/api\/uploads\/schema/, () => schema],
      ['GET', /\/api\/uploads\?page_size/, () => ({ total: 2, items: [upload({ errors: undefined }), upload({ upload_id: 'UPL-B', kind: 'single', file_name: null, rows_total: 1, rows_accepted: 1, rows_rejected: 0, high: 0, medium: 0, low: 1, limited_data: 0, errors: undefined, errors_total: 0 })] })],
      ['GET', /\/api\/uploads\/UPL-A$/, () => upload()],
      summaryRoute,
      ['GET', /\/api\/uploads\/UPL-A\/claims/, () => ({ items: rows, total: 2, page: 1, page_size: 50, pages: 1 })],
    ])
    renderApp(<Upload />)
    const hist = await screen.findByRole('table')
    expect(within(hist).getByText('claims.csv')).toBeInTheDocument()
    expect(within(hist).getByText('Single claim')).toBeInTheDocument()
    expect(within(hist).getAllByText('2').length).toBeGreaterThan(0)  // rejected / high counts
    await userEvent.click(within(hist).getByRole('button', { name: 'claims.csv' }))
    expect(await screen.findByRole('cell', { name: 'UPL-1' })).toBeInTheDocument()
  })
  it('has an empty state', async () => {
    mockFetch(base())
    renderApp(<Upload />)
    expect(await screen.findByText('No uploads yet.')).toBeInTheDocument()
  })
})


describe('Upload page: delete', () => {
  const list = (items: unknown[]) => ['GET', /\/api\/uploads\?page_size/, () => ({ items, total: items.length })] as Parameters<typeof mockFetch>[0][number]

  it('asks for confirmation, then deletes and refreshes the history', async () => {
    let items: unknown[] = [upload()]
    const calls = mockFetch([
      ['GET', /\/api\/uploads\/schema/, () => schema],
      ['GET', /\/api\/uploads\?page_size/, () => ({ items, total: items.length })],
      ['DELETE', /\/api\/uploads\/UPL-A$/, () => { items = []; return { upload_id: 'UPL-A', claims: 7, documents: 0 } }],
    ])
    renderApp(<Upload />)
    await userEvent.click(await screen.findByRole('button', { name: 'Delete claims.csv' }))
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false) // nothing is sent before the confirmation
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.url === '/api/uploads/UPL-A')).toBe(true))
    expect(await screen.findByText('No uploads yet.')).toBeInTheDocument()
  })

  it('Cancel sends nothing, and a refusal from the server is shown and the row stays', async () => {
    const calls = mockFetch([
      ['GET', /\/api\/uploads\/schema/, () => schema],
      list([upload()]),
      ['DELETE', /\/api\/uploads\/UPL-A$/, () => jsonRes({ detail: 'A decision is already recorded on a claim in this upload, so it is kept for the audit trail.' }, 409)],
    ])
    renderApp(<Upload />)
    await userEvent.click(await screen.findByRole('button', { name: 'Delete claims.csv' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Delete claims.csv' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    expect(await screen.findByText(/kept for the audit trail/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete claims.csv' })).toBeInTheDocument()
  })
})

describe('Upload page: summary and why flagged', () => {
  it('shows a plain summary, the common reasons, the top claims, and why each claim was flagged', async () => {
    mockFetch([
      ...base(),
      ['GET', /\/api\/uploads\?page_size/, () => ({ items: [upload()], total: 1 })],
      ['GET', /\/api\/uploads\/UPL-A$/, () => upload()],
      summaryRoute,
      ['GET', /\/api\/uploads\/UPL-A\/claims/, () => ({ items: rows, total: 2, page: 1, page_size: 50, pages: 1 })],
    ])
    renderApp(<Upload />)
    await userEvent.click(await screen.findByRole('button', { name: 'claims.csv' }))
    const box = await screen.findByRole('region', { name: 'Upload summary' })
    expect(within(box).getByText(/7 claim\(s\) scored: 2 High, 1 Medium, 4 Low/)).toBeInTheDocument()
    expect(within(box).getByText(/not that the claim is fraud/)).toBeInTheDocument()
    expect(within(box).getByText(/Same policy and procedure claimed within 14 days: 2 claims/)).toBeInTheDocument()
    expect(within(box).getByText(/Policy is very new: 1 claim$/)).toBeInTheDocument()
    expect(within(box).getByRole('button', { name: 'UPL-1' })).toBeInTheDocument()
    expect(within(box).getByText(/1 claim\(s\) used default values/)).toBeInTheDocument()
    expect(await screen.findByRole('columnheader', { name: 'Why this band' })).toBeInTheDocument()
    expect(screen.getAllByText('Same policy and procedure claimed within 14 days: +3.42').length).toBeGreaterThan(0)
    expect(screen.getByText('Hybrid score 60.0 is below the Medium cut-off 88.8')).toBeInTheDocument()  // a Low row says why it is Low
  })
})
