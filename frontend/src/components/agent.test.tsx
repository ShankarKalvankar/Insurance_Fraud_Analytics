import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '../lib/api'
import { jsonRes, mockFetch, renderApp, sse, sseRes } from '../test-utils'
import AgentPanel from './AgentPanel'
import MockBanner from './MockBanner'
import { StepText } from './RunView'
import Markdown from './Markdown'
import ReportCard from './ReportCard'

const mkStep = (id: number, node: string, status = 'ok', summary = `${node} done`) => ({
  id, node, status, started_at: '2026-12-14T10:00:00', finished_at: '2026-12-14T10:00:01', summary, tokens: null, cost: null,
})
const verdict = {
  risk: 'high', confidence: 0.95, reasons: ['Claim is 2.66x the procedure norm'], evidence: ['score:hybrid', 'doc:D3:bill_total'],
  recommended_action: 'refer_to_siu', summary: 'High risk. Refer to SIU.',
}
const evidence = { 'score:hybrid': 'Hybrid score 86 (band High)', 'doc:D3:bill_total': 'Itemized bill: Bill total 571,500 vs claimed 850,200' }

describe('agent panel: investigate -> live steps -> pause -> decision -> resume', () => {
  beforeEach(() => { vi.unstubAllGlobals(); setToken('T0K') })

  it('walks the whole flow and reconnects with ?after=<last step id>', async () => {
    let phase: 'none' | 'waiting' | 'done' = 'none'
    const calls = mockFetch([
      ['GET', /\/api\/runs\?claim_id=C1/, () => ({ items: phase === 'none' ? [] : [{ run_id: 'RUN-1', status: phase === 'waiting' ? 'waiting_for_approval' : 'completed' }], total: 1 })],
      ['POST', /\/investigate/, () => { phase = 'waiting'; return { run_id: 'RUN-1', status: 'running' } }],
      ['GET', /\/stream\?after=0/, () => sseRes([
        sse('step', mkStep(1, 'score', 'ok', 'Hybrid 88 (High)'), 1), sse('step', mkStep(2, 'enrich'), 2), sse('step', mkStep(3, 'doc_check', 'ok', '1 mismatch'), 3),
        sse('step', mkStep(4, 'investigate'), 4), sse('step', mkStep(5, 'approve', 'waiting_for_approval', "Recommended action 'refer_to_siu' needs approval"), 5),
        sse('waiting_for_approval', { status: 'waiting_for_approval' }),
      ])],
      ['GET', /\/stream\?after=5/, () => sseRes([sse('step', mkStep(6, 'approve', 'ok', 'Approve by analyst'), 6), sse('step', mkStep(7, 'report'), 7), sse('done', { status: 'completed' })])],
      ['GET', /\/api\/runs\/RUN-1$/, () => phase === 'waiting'
        ? { run_id: 'RUN-1', claim_id: 'C1', status: 'waiting_for_approval', started_at: '2026-12-14T10:00:00', finished_at: null, verdict, report: null, steps: [mkStep(5, 'approve', 'waiting_for_approval', "Recommended action 'refer_to_siu' needs approval")], decisions: [], evidence, state: {} }
        : { run_id: 'RUN-1', claim_id: 'C1', status: 'completed', started_at: '2026-12-14T10:00:00', finished_at: '2026-12-14T10:00:05', verdict: { ...verdict, final_action: 'refer_to_siu' }, report: '# Case report: C1\n\n## Verdict\n- Risk: **high**', steps: [], decisions: [{ decision: 'approve', comment: 'Bill does not match', decided_by: 'analyst', decided_at: '2026-12-14T10:00:04' }], evidence, state: { final_action: 'refer_to_siu' } }],
      ['POST', /\/decision/, () => { phase = 'done'; return { run_id: 'RUN-1', status: 'running' } }],
    ])
    renderApp(<AgentPanel claimId="C1" />)

    await userEvent.click(await screen.findByRole('button', { name: 'Investigate' }))

    // live progress up to the pause
    const form = await screen.findByRole('form', { name: 'Your decision' })
    expect(screen.getByText('Hybrid 88 (High)')).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Agent steps' })).getAllByRole('listitem')).toHaveLength(6)
    expect(await screen.findByText('Claim is 2.66x the procedure norm')).toBeInTheDocument()  // verdict reasons
    expect(screen.getByText('Itemized bill: Bill total 571,500 vs claimed 850,200')).toBeInTheDocument()  // evidence resolved to text
    const streamCall = calls.find((c) => /stream\?after=0/.test(c.url))!
    expect(new Headers(streamCall.init?.headers).get('Authorization')).toBe('Bearer T0K')  // fetch streaming, with the token

    // a comment is required
    const submit = within(form).getByRole('button', { name: 'Submit decision' })
    expect(submit).toBeDisabled()
    await userEvent.type(within(form).getByLabelText(/Comment/), 'ab')
    expect(submit).toBeDisabled()
    await userEvent.type(within(form).getByLabelText(/Comment/), 'c: bill does not match')
    expect(submit).toBeEnabled()

    // override shows the action picker
    await userEvent.click(within(form).getByLabelText(/Override/))
    expect(within(form).getByLabelText('Action')).toBeInTheDocument()
    await userEvent.click(within(form).getByLabelText(/Approve/))
    await userEvent.click(submit)

    const decisionCall = await waitFor(() => { const c = calls.find((x) => x.method === 'POST' && /decision/.test(x.url)); expect(c).toBeTruthy(); return c! })
    expect(decisionCall.body).toEqual({ decision: 'approve', comment: 'abc: bill does not match', override_action: null })

    // reconnect picks up after the last step the client had (id 5), then shows report and the final action
    await waitFor(() => expect(calls.some((c) => /stream\?after=5/.test(c.url))).toBe(true))
    expect(await screen.findByText('Case report')).toBeInTheDocument()
    expect(await screen.findByText(/Final action:/)).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Your decision' })).not.toBeInTheDocument()
  })

  it('shows a server error as a toast when the decision is rejected', async () => {
    mockFetch([
      ['GET', /\/api\/runs\?claim_id=C1/, () => ({ items: [{ run_id: 'RUN-1', status: 'waiting_for_approval' }], total: 1 })],
      ['GET', /\/stream/, () => sseRes([sse('step', mkStep(5, 'approve', 'waiting_for_approval', 'needs approval'), 5), sse('waiting_for_approval', {})])],
      ['GET', /\/api\/runs\/RUN-1$/, () => ({ run_id: 'RUN-1', claim_id: 'C1', status: 'waiting_for_approval', started_at: '2026-12-14T10:00:00', finished_at: null, verdict, report: null, steps: [mkStep(5, 'approve', 'waiting_for_approval', 'needs approval')], decisions: [], evidence, state: {} })],
      ['POST', /\/decision/, () => jsonRes({ detail: 'Run is completed, not waiting for approval' }, 409)],
    ])
    renderApp(<AgentPanel claimId="C1" />)
    const form = await screen.findByRole('form', { name: 'Your decision' })
    await userEvent.type(within(form).getByLabelText(/Comment/), 'looks wrong')
    await userEvent.click(within(form).getByRole('button', { name: 'Submit decision' }))
    expect(await screen.findByText(/not waiting for approval/)).toBeInTheDocument()
  })
})

describe('Case report card', () => {
  const REPORT = '# Case report: C1\n\n## Summary\nHigh risk band.\n- Claim is 2.66x the procedure norm'
  it('is closed by default; View shows it, Download PDF fetches the PDF, Send records a handoff', async () => {
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    let sent: unknown[] = []
    const calls = mockFetch([
      ['GET', /\/api\/reports\/recipients/, () => ({ recipients: ['SIU (Special Investigations Unit)', 'Medical reviewer'] })],
      ['GET', /\/api\/reports\/email-status/, () => ({ configured: false, missing: ['SMTP_HOST'], from: null, allowed_domains: [], max_recipients: 5 })],
      ['GET', /\/api\/runs\/RUN-1\/handoffs/, () => ({ items: sent })],
      ['GET', /\/api\/runs\/RUN-1\/report\.pdf/, () => new Response('%PDF-1.7', { status: 200, headers: { 'Content-Type': 'application/pdf' } })],
      ['POST', /\/api\/runs\/RUN-1\/handoffs/, (c) => {
        sent = [{ id: 1, run_id: 'RUN-1', claim_id: 'C1', sent_to: (c.body as { to: string }).to, channel: 'app', note: 'please review', sent_by: 'analyst', sent_at: '2026-12-18T09:00:00' }]
        return sent[0]
      }],
    ])
    renderApp(<ReportCard runId="RUN-1" claimId="C1" report={REPORT} />)
    expect(screen.getByText('Case report')).toBeInTheDocument()
    expect(screen.queryByText('Case report: C1')).not.toBeInTheDocument()  // closed: the report is not shown on top
    expect(screen.getByText(/The report for C1 is ready/)).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'View report' }))
    expect(screen.getByText('Case report: C1')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Hide report' })).toHaveAttribute('aria-expanded', 'true')

    await userEvent.click(screen.getByRole('button', { name: 'Download PDF' }))
    await waitFor(() => expect(calls.some((c) => c.url === '/api/runs/RUN-1/report.pdf')).toBe(true))

    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    const form = screen.getByRole('form', { name: 'Send report' })
    const submit = within(form).getByRole('button', { name: 'Send' })
    expect(submit).toBeDisabled()  // nobody chosen yet
    await userEvent.selectOptions(within(form).getByLabelText('Send to'), await within(form).findByRole('option', { name: 'Medical reviewer' }))
    await userEvent.type(within(form).getByLabelText(/Note/), 'please review')
    await userEvent.click(submit)
    const post = await waitFor(() => { const c = calls.find((x) => x.method === 'POST'); expect(c).toBeTruthy(); return c! })
    expect(post.body).toEqual({ to: 'Medical reviewer', note: 'please review' })
    expect(await screen.findByText('Medical reviewer', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Send report' })).not.toBeInTheDocument()
  })

  it('can send to someone not on the list', async () => {
    const calls = mockFetch([
      ['GET', /\/api\/reports\/recipients/, () => ({ recipients: ['Team lead'] })],
      ['GET', /\/api\/reports\/email-status/, () => ({ configured: false, missing: ['SMTP_HOST'], from: null, allowed_domains: [], max_recipients: 5 })],
      ['GET', /\/api\/runs\/RUN-1\/handoffs/, () => ({ items: [] })],
      ['POST', /\/api\/runs\/RUN-1\/handoffs/, () => ({ id: 2 })],
    ])
    renderApp(<ReportCard runId="RUN-1" claimId="C1" report={REPORT} />)
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    const form = screen.getByRole('form', { name: 'Send report' })
    await userEvent.selectOptions(within(form).getByLabelText('Send to'), 'Someone else…')
    await userEvent.type(within(form).getByLabelText('Name or team'), 'Priya (claims QA)')
    await userEvent.click(within(form).getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(calls.find((x) => x.method === 'POST')?.body).toEqual({ to: 'Priya (claims QA)', note: '' }))
  })
})

describe('Case report by email', () => {
  const REPORT = '# Case report: C1'
  const status = (configured: boolean) => ({ configured, missing: configured ? [] : ['SMTP_HOST', 'SMTP_FROM'], from: configured ? 'fraud-reports@co.example' : null, allowed_domains: configured ? ['co.example'] : [], max_recipients: 5 })

  it('emails the report to the typed addresses and lists it as emailed', async () => {
    let sent: unknown[] = []
    const calls = mockFetch([
      ['GET', /\/api\/reports\/recipients/, () => ({ recipients: ['Team lead'] })],
      ['GET', /\/api\/reports\/email-status/, () => status(true)],
      ['GET', /\/api\/runs\/RUN-1\/handoffs/, () => ({ items: sent })],
      ['POST', /\/api\/runs\/RUN-1\/email/, (c) => {
        sent = [{ id: 3, run_id: 'RUN-1', claim_id: 'C1', sent_to: (c.body as { to: string[] }).to.join(', '), channel: 'email', note: '', sent_by: 'analyst', sent_at: '2026-12-18T09:00:00' }]
        return sent[0]
      }],
    ])
    renderApp(<ReportCard runId="RUN-1" claimId="C1" report={REPORT} />)
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    const form = screen.getByRole('form', { name: 'Send report' })
    await userEvent.click(within(form).getByLabelText('By email'))
    const input = await within(form).findByLabelText('Email addresses')
    expect(within(form).getByText(/Only co.example addresses/)).toBeInTheDocument()
    expect(within(form).getByText(/send it only to people allowed to see them/)).toBeInTheDocument()
    const submit = within(form).getByRole('button', { name: 'Send email' })
    expect(submit).toBeDisabled()
    await userEvent.type(input, 'a@co.example, b@co.example')
    await userEvent.click(submit)
    await waitFor(() => expect(calls.find((x) => x.method === 'POST')?.url).toBe('/api/runs/RUN-1/email'))
    expect(calls.find((x) => x.method === 'POST')!.body).toEqual({ to: ['a@co.example', 'b@co.example'], note: '' })
    expect(await screen.findByText(/Emailed to/)).toBeInTheDocument()
    expect(calls.some((x) => x.method === 'POST' && /handoffs/.test(x.url))).toBe(false)
  })

  it('says email is not set up and cannot send it; a refusal from the server is shown', async () => {
    mockFetch([
      ['GET', /\/api\/reports\/recipients/, () => ({ recipients: [] })],
      ['GET', /\/api\/reports\/email-status/, () => status(false)],
      ['GET', /\/api\/runs\/RUN-1\/handoffs/, () => ({ items: [] })],
    ])
    renderApp(<ReportCard runId="RUN-1" claimId="C1" report={REPORT} />)
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    const form = screen.getByRole('form', { name: 'Send report' })
    await userEvent.click(within(form).getByLabelText('By email'))
    expect(await within(form).findByText(/Email is not set up on the server yet. Add SMTP_HOST and SMTP_FROM/)).toBeInTheDocument()
    expect(within(form).queryByLabelText('Email addresses')).not.toBeInTheDocument()
    expect(within(form).getByRole('button', { name: 'Send email' })).toBeDisabled()
  })

  it('shows the server reason when an address is refused', async () => {
    mockFetch([
      ['GET', /\/api\/reports\/recipients/, () => ({ recipients: [] })],
      ['GET', /\/api\/reports\/email-status/, () => status(true)],
      ['GET', /\/api\/runs\/RUN-1\/handoffs/, () => ({ items: [] })],
      ['POST', /\/api\/runs\/RUN-1\/email/, () => jsonRes({ detail: 'Email can only go to co.example addresses (not x@gmail.example)' }, 422)],
    ])
    renderApp(<ReportCard runId="RUN-1" claimId="C1" report={REPORT} />)
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    const form = screen.getByRole('form', { name: 'Send report' })
    await userEvent.click(within(form).getByLabelText('By email'))
    await userEvent.type(await within(form).findByLabelText('Email addresses'), 'x@gmail.example')
    await userEvent.click(within(form).getByRole('button', { name: 'Send email' }))
    expect(await within(form).findByRole('alert')).toHaveTextContent('Email can only go to co.example addresses')
  })
})

describe('AgentPanel for a Low-band claim', () => {
  it('has no Investigate button and shows why the claim is Low', async () => {
    const calls = mockFetch([['GET', /\/api\/runs\?claim_id=C9/, () => ({ items: [], total: 0 })]])
    renderApp(<AgentPanel claimId="C9" whyLow={['Hybrid score 60.0 is below the Medium cut-off 88.8', 'No rule factor fired']} />)
    const box = await screen.findByTestId('why-low')
    expect(within(box).getByText(/not sent for investigation/)).toBeInTheDocument()
    expect(within(box).getByText('Hybrid score 60.0 is below the Medium cut-off 88.8')).toBeInTheDocument()
    expect(within(box).getByText('No rule factor fired')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Investigate/ })).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })
})

describe('mock LLM banner', () => {
  beforeEach(() => vi.unstubAllGlobals())
  it('is shown for the mock provider', async () => {
    mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'mock' })]])
    renderApp(<MockBanner />)
    expect(await screen.findByText(/Mock LLM is active/)).toBeInTheDocument()
  })
  it('is hidden for a real provider', async () => {
    const calls = mockFetch([['GET', /\/api\/health/, () => ({ llm_provider: 'anthropic' })]])
    renderApp(<MockBanner />)
    await waitFor(() => expect(calls.length).toBe(1))
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByText(/Mock LLM is active/)).not.toBeInTheDocument()
  })
})

describe('Markdown', () => {
  it('renders headings, bullets and bold, and never injects HTML', () => {
    const { container } = renderApp(<Markdown text={'# Title\n\n## Part\n- one **bold**\n- two\n\n<script>alert(1)</script>'} />)
    expect(screen.getByRole('heading', { name: 'Title' })).toBeInTheDocument()
    expect(container.querySelectorAll('li')).toHaveLength(2)
    expect(container.querySelector('strong')?.textContent).toBe('bold')
    expect(container.querySelector('script')).toBeNull()
    expect(screen.getByText('<script>alert(1)</script>')).toBeInTheDocument()
  })
})


describe('StepText', () => {
  const reason = 'Fallback: model wording rejected twice (summary: name the mismatched field bill_total or give both figures (571,500 and 850,200): a document word alone is not enough); used the deterministic summary'
  it('shows a short text as it is', () => {
    renderApp(<StepText text="Risk high (0.95)" />)
    expect(screen.getByText('Risk high (0.95)')).toBeInTheDocument()
    expect(screen.queryByText(/show full text/)).toBeNull()
  })
  it('keeps the whole long reason, one click away, never cut off', async () => {
    renderApp(<StepText text={reason} />)
    expect(screen.getByText(/show full text/)).toBeInTheDocument()
    expect(screen.getByTestId('step-full-text')).toHaveTextContent(reason)
  })
})
