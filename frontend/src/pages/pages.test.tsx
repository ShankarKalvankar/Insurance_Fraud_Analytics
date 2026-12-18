import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '../lib/api'
import { mockFetch, renderApp, sse, sseRes } from '../test-utils'
import Alerts from './Alerts'
import Audit from './Audit'
import Live from './Live'
import Runs from './Runs'

beforeEach(() => { vi.unstubAllGlobals(); setToken('T0K') })

describe('Alerts', () => {
  it('lists open alerts and acknowledges one with a comment', async () => {
    let acked = false
    const calls = mockFetch([
      ['GET', /\/api\/alerts/, () => ({ items: [{ alert_id: 'ALERT-1', rule_id: 'ALR-001', claim_id: 'C9', severity: 'High', message: 'High-value claim C9', triggered_at: '2026-11-18T06:25:11', acknowledged: acked, acknowledged_by: null }], total: 1, open: acked ? 0 : 1 })],
      ['POST', /\/alerts\/ALERT-1\/ack/, () => { acked = true; return { alert_id: 'ALERT-1', acknowledged: true } }],
    ])
    renderApp(<Alerts />)
    expect(await screen.findByText('High-value claim C9')).toBeInTheDocument()
    expect(calls[0].url).toContain('status=open')
    await userEvent.click(screen.getByRole('button', { name: 'Acknowledge' }))
    await userEvent.type(screen.getByLabelText('Comment (optional)'), 'checked with hospital')
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ comment: 'checked with hospital' }))
    expect(await screen.findByText('✓ Acknowledged')).toBeInTheDocument()
  })
  it('shows an error toast when acknowledging fails (already acknowledged elsewhere)', async () => {
    mockFetch([
      ['GET', /\/api\/alerts/, () => ({ items: [{ alert_id: 'A2', rule_id: 'R', claim_id: 'C', severity: 'Low', message: 'm', triggered_at: '2026-01-01T00:00:00', acknowledged: false, acknowledged_by: null }], total: 1, open: 1 })],
      ['POST', /ack/, () => new Response(JSON.stringify({ detail: 'Alert already acknowledged' }), { status: 409 })],
    ])
    renderApp(<Alerts />)
    await userEvent.click(await screen.findByRole('button', { name: 'Acknowledge' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    expect(await screen.findByText(/already acknowledged/)).toBeInTheDocument()
  })
})

describe('Audit log', () => {
  it('filters by event type and claim through the API query', async () => {
    const calls = mockFetch([['GET', /\/api\/audit/, () => ({ items: [{ id: 1, ts: '2026-12-14T10:00:00', user: 'analyst', action: 'decision.approve', entity_type: 'agent_run', entity_id: 'RUN-1', claim_id: 'C1', before: { status: 'waiting_for_approval' }, after: { decision: 'approve' }, detail: 'Bill mismatch' }], total: 1, page: 1, page_size: 50 })]])
    renderApp(<Audit />)
    expect(await screen.findByText('decision.approve')).toBeInTheDocument()
    expect(screen.getByText(/waiting_for_approval/)).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Event type'), 'decision')
    await waitFor(() => expect(calls.some((c) => c.url.includes('type=decision'))).toBe(true))
    await userEvent.type(screen.getByLabelText('Claim id'), 'C1')
    await waitFor(() => expect(calls.some((c) => c.url.includes('claim_id=C1'))).toBe(true))
  })
})

describe('Agent runs', () => {
  it('lists runs with status, verdict and duration, and filters by status', async () => {
    const calls = mockFetch([['GET', /\/api\/runs/, () => ({ items: [
      { run_id: 'RUN-A', claim_id: 'C1', status: 'waiting_for_approval', started_at: '2026-12-14T10:00:00', finished_at: null, started_by: 'analyst', verdict: { risk: 'high', recommended_action: 'refer_to_siu', confidence: 0.9, reasons: [], evidence: [], summary: '' }, report: null },
      { run_id: 'RUN-B', claim_id: 'C2', status: 'cleared', started_at: '2026-12-14T10:00:00', finished_at: '2026-12-14T10:00:01', started_by: 'analyst', verdict: null, report: null },
    ], total: 2, page: 1, page_size: 25 })]])
    renderApp(<Runs />)
    expect(await screen.findByRole('link', { name: 'RUN-A' })).toHaveAttribute('href', '/runs/RUN-A')
    expect(screen.getByText('Waiting for approval', { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByText('in progress')).toBeInTheDocument()
    expect(screen.getByText('1.0s')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'failed')
    await waitFor(() => expect(calls.some((c) => c.url.includes('status=failed'))).toBe(true))
  })
  it('lists the reports sent inside the app', async () => {
    mockFetch([
      ['GET', /\/api\/runs/, () => ({ items: [], total: 0, page: 1, page_size: 25 })],
      ['GET', /\/api\/reports\/sent/, () => ({ items: [{ id: 1, run_id: 'RUN-A', claim_id: 'C1', sent_to: 'SIU (Special Investigations Unit)', channel: 'app', note: 'urgent', sent_by: 'analyst', sent_at: '2026-12-18T09:00:00' }] })],
    ])
    renderApp(<Runs />)
    const sec = await screen.findByRole('region', { name: 'Sent reports' })
    expect(await within(sec).findByText('SIU (Special Investigations Unit)')).toBeInTheDocument()
    expect(within(sec).getByRole('link', { name: 'RUN-A' })).toHaveAttribute('href', '/runs/RUN-A')
    expect(within(sec).getByText('urgent')).toBeInTheDocument()
    expect(within(sec).getByText('In app')).toBeInTheDocument()
  })
  it('has an empty state', async () => {
    mockFetch([['GET', /\/api\/runs/, () => ({ items: [], total: 0, page: 1, page_size: 25 })]])
    renderApp(<Runs />)
    expect(await screen.findByText(/No runs yet/)).toBeInTheDocument()
  })
})

describe('Live claims', () => {
  it('replays the next arrival and shows the run live', async () => {
    let replayed = false
    const items = () => [
      { claim_id: 'DEMO-CLM-011531', policy_number: 'P1', hospital_id: 'H05', procedure_code: 'PROC-X', claim_amount: 850200, submitted_on: '2026-11-18', rule_score: 60, ml_prob: 0.3, hybrid_score: 86.3, risk_band: 'High', run_id: replayed ? 'RUN-9' : null, run_status: replayed ? 'running' : null },
      { claim_id: 'DEMO-CLM-011532', policy_number: 'P2', hospital_id: 'H01', procedure_code: 'PROC-Y', claim_amount: 40000, submitted_on: '2026-11-18', rule_score: 0, ml_prob: 0.01, hybrid_score: 10, risk_band: 'Low', run_id: null, run_status: null },
    ]
    const calls = mockFetch([
      ['GET', /\/api\/live\/claims/, () => ({ items: items(), total: 2, next_to_replay: replayed ? 'DEMO-CLM-011532' : 'DEMO-CLM-011531' })],
      ['POST', /\/claims\/live\/replay/, () => { replayed = true; return { run_id: 'RUN-9', claim_id: 'DEMO-CLM-011531', status: 'running', live_arrivals: 2 } }],
      ['GET', /\/stream/, () => sseRes([sse('step', { id: 1, node: 'score', status: 'ok', started_at: null, finished_at: null, summary: 'Hybrid 86.3 (High)', tokens: null, cost: null }, 1)], false)],
      ['GET', /\/api\/runs\/RUN-9$/, () => ({ run_id: 'RUN-9', claim_id: 'DEMO-CLM-011531', status: 'running', started_at: '2026-12-14T10:00:00', finished_at: null, verdict: null, report: null, steps: [], decisions: [], evidence: {}, state: {} })],
    ])
    renderApp(<Live />)
    const btn = await screen.findByRole('button', { name: /Replay next \(DEMO-CLM-011531\)/ })
    expect(screen.getAllByText('Not replayed', { selector: 'span' })).toHaveLength(2)
    await userEvent.click(btn)
    expect(await screen.findByText('Live run for DEMO-CLM-011531')).toBeInTheDocument()
    expect(await screen.findByText('Hybrid 86.3 (High)', { selector: 'span' })).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/claims/live/replay'))).toBe(true)
    expect(await screen.findByRole('button', { name: /Replay next \(DEMO-CLM-011532\)/ })).toBeInTheDocument()
    const row = screen.getByRole('link', { name: 'DEMO-CLM-011531' }).closest('tr')!
    expect(within(row).getByText('Running')).toBeInTheDocument()
  })
})

describe('Live claims after an API restart', () => {
  it('shows an interrupted run as failed, offers it again as the next replay, and replays it', async () => {
    let replayed = false
    const row = (over: object) => ({ claim_id: 'DEMO-CLM-011548', policy_number: 'P1', hospital_id: 'H05', procedure_code: 'X', claim_amount: 1, submitted_on: '2026-11-18', rule_score: 1, ml_prob: 0.1, hybrid_score: 85.4, risk_band: 'Low', run_id: null, run_status: null, ...over })
    const calls = mockFetch([
      ['GET', /\/api\/live\/claims/, () => ({ items: [row(replayed ? { run_id: 'RUN-2', run_status: 'running' } : { run_id: 'RUN-1', run_status: 'failed' })], total: 1, next_to_replay: replayed ? null : 'DEMO-CLM-011548' })],
      ['POST', /\/claims\/live\/replay/, () => { replayed = true; return { run_id: 'RUN-2', claim_id: 'DEMO-CLM-011548', status: 'running', live_arrivals: 1 } }],
      ['GET', /\/stream/, () => sseRes([], false)],
      ['GET', /\/api\/runs\/RUN-2$/, () => ({ run_id: 'RUN-2', claim_id: 'DEMO-CLM-011548', status: 'running', started_at: '2026-12-15T10:00:00', finished_at: null, verdict: null, report: null, steps: [], decisions: [], evidence: {}, state: {} })],
    ])
    renderApp(<Live />)
    const tr = (await screen.findByRole('link', { name: 'DEMO-CLM-011548' })).closest('tr')!
    expect(within(tr).getByText('Failed')).toBeInTheDocument()
    await userEvent.click(await screen.findByRole('button', { name: /Replay next \(DEMO-CLM-011548\)/ }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/claims/live/replay'))).toBe(true))
    expect(await screen.findByText('Live run for DEMO-CLM-011548')).toBeInTheDocument()
  })
  it('shows an empty state when there are no arrivals, and an error with retry when the API is down', async () => {
    mockFetch([['GET', /\/api\/live\/claims/, () => ({ items: [], total: 0, next_to_replay: null })]])
    const { unmount } = renderApp(<Live />)
    expect(await screen.findByText('No live arrivals found.')).toBeInTheDocument()
    unmount()
    vi.unstubAllGlobals()
    mockFetch([['GET', /\/api\/live\/claims/, () => new Response(JSON.stringify({ detail: 'Database not built' }), { status: 503 })]])
    renderApp(<Live />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Database not built')
  })
})
