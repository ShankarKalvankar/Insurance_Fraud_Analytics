import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '../lib/api'
import { mockFetch, renderApp } from '../test-utils'
import ClaimDetail from './ClaimDetail'
import Claims from './Claims'

// jsdom has no layout: give the virtualised list a size so it renders rows
const sizes = { h: Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientHeight'), w: Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientWidth') }
beforeEach(() => {
  vi.unstubAllGlobals()
  setToken('T0K')
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, value: 800 })
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, value: 1400 })
})
afterEach(() => {
  if (sizes.h) Object.defineProperty(HTMLElement.prototype, 'clientHeight', sizes.h)
  if (sizes.w) Object.defineProperty(HTMLElement.prototype, 'clientWidth', sizes.w)
})

const claim = (id: string, band: string, hybrid: number) => ({
  claim_id: id, lob: 'Health', claim_status: 'Submitted', submission_date: '2026-11-18', claim_amount: 850200, claimant_name: 'A', hospital_id: 'H05', hospital_name: 'H', hospital_on_watchlist: true,
  procedure_code: 'P', procedure_desc: 'Angioplasty', rule_score: 60, ml_prob: 0.15, ml_percentile: 97, hybrid_score: hybrid, risk_band: band, alert_count: 0, has_alert: false,
})

describe('Claims queue and the side panel', () => {
  it('opens a claim in the right-side panel without leaving the list, and closes it with Esc', async () => {
    mockFetch([
      ['GET', /\/api\/overview/, () => ({ by_hospital: [], by_procedure: [] })],
      ['GET', /\/api\/claims\?/, () => ({ items: [claim('C-1', 'High', 97.7), claim('C-2', 'Low', 12)], total: 2, page: 1, page_size: 200, pages: 1 })],
      ['GET', /\/api\/claims\/C-1$/, () => ({ claim: { claim_id: 'C-1', claim_amount: 850200, submission_date: '2026-11-18' }, is_live_arrival: false, policy: null, customer: null, hospital: null, procedure_norm: null,
        scores: { rule_score: 60, rule_band: 'High', ml_prob: 0.15, ml_percentile: 97, hybrid_score: 97.7, risk_band: 'High', flagged: true, isolation_score: 0.4, model_version: 'v1', scored_at: '2026-11-18T00:00:00' },
        rule_factors: [], shap_reasons: [], severity: null, cohort: null, alerts: [] })],
      ['GET', /\/api\/claims\/C-1\/summary/, () => ({ headline: 'High risk', why_flagged: ['Because'], check_next: ['Check it'], expected_range: null, limited_data: [], documents: 'No documents uploaded.', provider: 'mock', note: null, generated_at: '' })],
      ['GET', /\/api\/claims\/C-1\/documents/, () => ({ claim_id: 'C-1', documents: [], mismatches: [], summary: { documents: 0, fields: 0, mismatches: 0, uncertain: 0, duplicates: 0 } })],
      ['GET', /\/api\/claims\/C-1\/events/, () => []],
      ['GET', /\/api\/runs\?claim_id=C-1/, () => ({ items: [], total: 0 })],
    ])
    renderApp(<Claims />)
    const row = (await screen.findByText('C-1')).closest('[role="row"]') as HTMLElement
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    row.focus()
    await userEvent.click(row)
    const panel = await screen.findByRole('dialog', { name: 'Claim C-1' })
    expect(await within(panel).findByText('Because')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Claims queue' })).toBeInTheDocument()  // the list is still there
    expect(screen.getByText('C-2')).toBeInTheDocument()
    expect(within(panel).getByRole('link', { name: /Open the full claim page/ })).toHaveAttribute('href', '/claims/C-1')
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(row).toHaveFocus()
    await userEvent.keyboard('{Enter}')  // keyboard: Enter on the focused row opens it again
    expect(await screen.findByRole('dialog', { name: 'Claim C-1' })).toBeInTheDocument()
  })
})

describe('full claim page for an uploaded claim', () => {
  it('shows the uploaded and limited-data markers with the reasons', async () => {
    mockFetch([
      ['GET', /\/api\/claims\/UPL-9$/, () => ({ claim: { claim_id: 'UPL-9', claim_amount: 1000, source_system: 'UPLOAD', claim_status: 'Submitted' }, is_live_arrival: false, is_upload: true, policy: null, customer: null, hospital: null, procedure_norm: null,
        scores: { rule_score: 0, rule_band: 'Low', ml_prob: 0.01, ml_percentile: 60, hybrid_score: 60, risk_band: 'Low', flagged: false, isolation_score: 0.4, model_version: 'v1', scored_at: '2026-12-15T09:00:00' },
        rule_factors: [], shap_reasons: [], severity: null, cohort: null, alerts: [], upload: { upload_id: 'UPL-A', row_number: 2, file_name: 'x.csv', limited_data: true, limited_reasons: ['Policy NEW-1 is not in the warehouse, so there is no claim history for it.'], scored: true } })],
      ['GET', /\/api\/claims\/UPL-9\/events/, () => []],
      ['GET', /\/api\/claims\/UPL-9\/documents/, () => ({ claim_id: 'UPL-9', documents: [], mismatches: [], summary: { documents: 0, fields: 0, mismatches: 0, uncertain: 0, duplicates: 0 } })],
      ['GET', /\/api\/runs\?claim_id=UPL-9/, () => ({ items: [], total: 0 })],
    ])
    renderApp(<Routes><Route path="/claims/:claimId" element={<ClaimDetail />} /></Routes>, '/claims/UPL-9')
    expect(await screen.findByText('Uploaded claim (UPL-A)')).toBeInTheDocument()
    expect(screen.getAllByText('⚠ Limited data').length).toBeGreaterThan(0)
    expect(screen.getByText(/Policy NEW-1 is not in the warehouse/)).toBeInTheDocument()
  })
})
