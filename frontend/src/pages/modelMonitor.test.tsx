import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { setToken } from '../lib/api'
import { jsonRes, mockFetch, renderApp } from '../test-utils'
import ModelMonitor from './ModelMonitor'

const ev = (roc: number, pr: number, r5: number, flagged: number, curves = true) => ({
  n: 9347, n_fraud: 192, roc_auc: roc, pr_auc: pr, threshold: 1, flagged, precision: 0.136, recall: 0.411, recall_at_top5pct: r5,
  ...(curves ? { pr_curve: [[0, 1], [0.5, 0.2], [1, 0.02]], roc_curve: [[0, 0], [0.3, 0.7], [1, 1]] } : {}),
})
const section = (scale = 1) => ({
  xgboost_extended: ev(0.815 * scale, 0.187 * scale, 0.391, 580), hybrid_extended: ev(0.815 * scale, 0.185 * scale, 0.391, 580),
  xgboost: ev(0.744, 0.103, 0.292, 667), hybrid: ev(0.752, 0.108, 0.302, 720), rules: ev(0.727, 0.078, 0.229, 222),
  logreg: ev(0.762, 0.096, 0.25, 685), random_forest: ev(0.745, 0.114, 0.302, 614), isolation_forest: ev(0.722, 0.058, 0.214, 671),
})
const METRICS = {
  model_version: 'xgbx-test', trained_at: '2026-12-15T09:00:00+00:00', main_model: 'xgboost_extended', seed: 42,
  thresholds: { hybrid: 93.5, medium_hybrid: 88.8 },
  settings: { hybrid_ml_weight: 1, hybrid_ml_weight_base: 0.7, medium_target_recall: 0.6, cost_investigation: 5000, fraud_loss_fraction: 0.4 },
  split: { train_rows: 1, train_fraud: 1, val_rows: 1, val_fraud: 1, split_date: '2025-01-01' },
  threshold_policy: 'all thresholds are chosen on the validation period scores only',
  comparison: {}, holdout_live_health: section(), validation_time_split: section(0.6), cv_train_period: {},
  feature_importance: [{ feature: 'duplicate_within_14d', gain: 724 }, { feature: 'is_ring_doctor', gain: 526 }],
  feature_importance_base: [{ feature: 'amount_to_norm_ratio', gain: 300 }],
  extended_model: {
    hybrid_ml_weight: 1, weight_policy: 'ML weight picked on validation PR-AUC', medium_policy: 'x', ring_doctors: [],
    weight_grid: Object.fromEntries([0.5, 0.7, 1].map((w) => [String(w), { validation: { roc_auc: 0.8, pr_auc: w / 4, recall_at_top5pct: 0.4 }, holdout: { roc_auc: 0.8, pr_auc: w / 5, recall_at_top5pct: 0.3 } }])),
  },
}
// at cut-off t: flagged shrinks, precision grows, recall shrinks
const SWEEP = {
  dataset: 'holdout: health claims', n: 9347, n_fraud: 192, cost_if_flag_nothing: 20_000_000, cost_investigation: 5000, high: 93.5, medium: 88.8, ml_weight: 1,
  points: Array.from({ length: 201 }, (_, i) => { const t = i / 2; const flagged = Math.round(9347 * (1 - t / 100)); const recall = 1 - t / 100; return { t, flagged, tp: Math.round(192 * recall), fp: flagged - Math.round(192 * recall), fn: 192 - Math.round(192 * recall), precision: flagged ? Math.round(192 * recall) / flagged : null, recall, cost: 1e6 + t * 1e4 } }),
}

beforeEach(() => { vi.unstubAllGlobals(); setToken('T0K') })

describe('Model monitor', () => {
  it('compares main, baseline and rules, marks the best values and tags every model with its role', async () => {
    const calls = mockFetch([['GET', /\/model\/metrics/, () => METRICS], ['GET', /threshold-sweep/, () => SWEEP]])
    renderApp(<ModelMonitor />)
    expect(screen.getByRole('heading', { name: 'Model monitor' })).toBeInTheDocument() // the title shows while loading
    expect(screen.getByRole('status')).toHaveTextContent('Loading model metrics…')
    const main = (await screen.findByText('XGBoost, extended features')).closest('tr')!
    expect(calls[0].url).toContain('curves=true')
    expect(within(main).getByText('MAIN')).toBeInTheDocument()
    expect(within(main).getAllByText(/✓/).length).toBeGreaterThan(0) // best ROC / PR / recall@5% written out, not only coloured
    const base = screen.getByText('XGBoost, base features').closest('tr')!
    expect(within(base).getByText('BASELINE')).toBeInTheDocument()
    expect(within(base).queryByText(/✓/)).toBeNull()
    expect(screen.getAllByText('Rules only').length).toBeGreaterThan(0)
    expect(screen.getByText('93.5')).toBeInTheDocument() // High cut-off tile
    expect(screen.getByText('✓ chosen', { exact: false }).closest('tr')).toHaveTextContent('100%')
  })

  it('switches between holdout and validation numbers', async () => {
    mockFetch([['GET', /\/model\/metrics/, () => METRICS], ['GET', /threshold-sweep/, () => SWEEP]])
    renderApp(<ModelMonitor />)
    const row = async () => (await screen.findByText('XGBoost, extended features')).closest('tr')!
    expect(within(await row()).getByText(/0\.815/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Validation/ }))
    expect(within(await row()).getByText(/0\.489/)).toBeInTheDocument()
    expect(screen.getByText(/those three columns are optimistic/)).toBeInTheDocument()
  })

  it('threshold slider updates flagged, precision and recall without another request', async () => {
    const calls = mockFetch([['GET', /\/model\/metrics/, () => METRICS], ['GET', /threshold-sweep/, () => SWEEP]])
    renderApp(<ModelMonitor />)
    const slider = await screen.findByLabelText(/Risk-score cut-off/)
    const stats = () => screen.getByTestId('sweep-stats')
    await waitFor(() => expect(within(stats()).getByText('Flagged')).toBeInTheDocument())
    expect(slider).toHaveValue('93.5') // starts at the High cut-off
    const before = calls.length
    fireEvent.change(slider, { target: { value: '50' } })
    await waitFor(() => expect(stats()).toHaveTextContent('4,674')) // 9347 * 0.5 rounded
    expect(stats()).toHaveTextContent('50.0%')   // recall at t=50
    expect(stats()).toHaveTextContent('96 of 192 frauds caught')
    expect(calls.length).toBe(before) // no extra API calls
    await userEvent.click(screen.getByRole('button', { name: /Medium cut-off/ }))
    expect(slider).toHaveValue('88.8')
  })

  it('shows an empty state when no model is trained and an error with retry otherwise', async () => {
    mockFetch([['GET', /\/model\/metrics/, () => jsonRes({ detail: 'No metrics yet' }, 404)]])
    const { unmount } = renderApp(<ModelMonitor />)
    expect(await screen.findByText('No trained model yet.')).toBeInTheDocument()
    unmount()
    vi.unstubAllGlobals()
    mockFetch([['GET', /\/model\/metrics/, () => jsonRes({ detail: 'boom' }, 500)]])
    renderApp(<ModelMonitor />)
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('shows a loading placeholder first', () => {
    mockFetch([['GET', /\/model\/metrics/, () => new Promise(() => {})]])
    renderApp(<ModelMonitor />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading model metrics…')
  })
})
