export type RiskBand = 'High' | 'Medium' | 'Low'

export interface ClaimRow {
  claim_id: string
  lob: string
  claim_status: string
  submission_date: string
  claim_amount: number
  claimant_name: string | null
  hospital_id: string | null
  hospital_name: string | null
  hospital_on_watchlist: boolean | null
  procedure_code: string | null
  procedure_desc: string | null
  rule_score: number | null
  ml_prob: number | null
  ml_percentile: number | null
  hybrid_score: number | null
  risk_band: RiskBand | null
  alert_count: number
  has_alert: boolean
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface Overview {
  kpis: {
    total_claims: number
    health_claims: number
    scored_claims: number
    flagged: number
    medium_risk: number
    total_claimed: number
    open_alerts: number
    fraud_review_rate: number
  }
  by_hospital: { hospital_id: string; hospital_name: string; on_watchlist: boolean; claims: number; flagged: number; flag_rate: number }[]
  by_procedure: { procedure_code: string; procedure_desc: string; claims: number; flagged: number; flag_rate: number }[]
  monthly: { month: string; claims: number; health_claims: number; flagged: number }[]
  by_status: { claim_status: string; claims: number }[]
  settings: { hybrid_ml_weight: number; risk_high_hybrid: number; risk_medium_hybrid: number }
}

export interface RuleFactor { factor: string; detail: string; points: number }
export interface ShapReason { feature: string; value: number | null; contribution: number; text: string }

export interface ClaimDetail {
  claim: Record<string, string | number | boolean | null>
  /** why a Low-band claim is Low (empty for other bands) */
  why_low?: string[]
  is_live_arrival: boolean
  policy: Record<string, string | number | boolean | null> | null
  customer: Record<string, string | number | boolean | null> | null
  hospital: Record<string, string | number | boolean | null> | null
  procedure_norm: { norm_amount: number; typical_los_days: number } | null
  scores: {
    rule_score: number | null
    rule_band: string | null
    ml_prob: number | null
    ml_percentile: number | null
    hybrid_score: number | null
    risk_band: RiskBand | null
    flagged: boolean
    isolation_score: number | null
    model_version: string
    scored_at: string
  } | null
  rule_factors: RuleFactor[]
  shap_reasons: ShapReason[]
  severity: { severity_estimate: number; severity_low_p10: number; severity_high_p90: number; actual_vs_estimate: number } | null
  cohort: { cohort_size: number; cohort_p25: number; cohort_median: number; cohort_p75: number; percentile_in_cohort: number } | null
  alerts: { alert_id: string; rule_id: string; severity: string; message: string; triggered_at: string; acknowledged: boolean }[]
  is_upload?: boolean
  upload?: { upload_id: string; row_number: number | null; file_name: string | null; limited_data: boolean; limited_reasons: string[]; scored: boolean }
}

export interface ClaimEvent { event_id: string; status: string; event_ts: string; approved_amount: number | null; source_system: string }

export type FieldStatus = 'match' | 'mismatch' | 'uncertain' | 'missing'
export interface DocField {
  field_name: string
  value: string | null
  confidence: number | null
  expected: string | number | null
  status: FieldStatus
  severity: 'high' | 'medium' | 'low' | null
  note: string | null
}
export interface ClaimDocument {
  document_id: string
  file_name: string
  mime_type: string
  uploaded_at: string
  uploaded_by: string
  doc_type: string
  url: string
  file_exists: boolean
  duplicate_of: string | null
  fields: DocField[]
  check_status?: 'pending' | 'not_checked_mock' | 'not_checked' | 'checked' | 'failed'
  checked_with?: string | null
  note?: string | null
}
export interface DocsResponse {
  claim_id: string
  documents: ClaimDocument[]
  mismatches: { document_id: string; doc_type: string; field_name: string; value: string; expected: string | number; severity: string; note: string }[]
  summary: { documents: number; fields: number; mismatches: number; uncertain: number; duplicates: number }
  notice?: string | null
  not_checked?: boolean
}

export interface ModelMetrics {
  model_version: string
  trained_at: string
  main_model: string
  thresholds: { hybrid: number; medium_hybrid: number }
  comparison: {
    dataset: string
    main_extended_xgboost: Record<string, number>
    baseline_base_xgboost: Record<string, number>
    main_hybrid: Record<string, number>
    baseline_hybrid: Record<string, number>
    winner: Record<string, 'main' | 'baseline'>
    caveat: string
  }
}

export type RunStatus = 'running' | 'waiting_for_approval' | 'completed' | 'failed' | 'cleared'

export interface Verdict {
  risk: 'low' | 'medium' | 'high'
  confidence: number
  reasons: string[]
  evidence: string[]
  recommended_action: Action
  summary: string
  final_action?: string | null
  risk_band?: string | null
}
export type Action = 'clear' | 'request_documents' | 'hold' | 'refer_to_siu'

export interface RunStep {
  id: number
  node: string
  status: 'ok' | 'failed' | 'fallback' | 'skipped' | 'waiting_for_approval'
  started_at: string | null
  finished_at: string | null
  summary: string | null
  tokens: number | null
  cost: number | null
}

export interface Run {
  run_id: string
  claim_id: string
  status: RunStatus
  started_at: string
  finished_at: string | null
  started_by: string | null
  verdict: Verdict | null
  report: string | null
}

export interface RunDetail extends Run {
  steps: RunStep[]
  decisions: { decision: string; comment: string; decided_by: string; decided_at: string }[]
  evidence: Record<string, string>
  state: { final_action?: string | null; risk_band?: string | null; hybrid_score?: number | null }
}

export interface Alert {
  alert_id: string
  rule_id: string
  claim_id: string
  severity: string
  message: string
  triggered_at: string
  acknowledged: boolean
  acknowledged_by: string | null
}

export interface AuditRow {
  id: number
  ts: string
  user: string
  action: string
  entity_type: string
  entity_id: string | null
  claim_id: string | null
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  detail: string | null
}

export interface LiveClaim {
  claim_id: string
  policy_number: string
  hospital_id: string
  procedure_code: string
  claim_amount: number
  submitted_on: string
  rule_score: number | null
  ml_prob: number | null
  hybrid_score: number | null
  risk_band: RiskBand | null
  run_id: string | null
  run_status: RunStatus | null
}

export interface Paged<T> { items: T[]; total: number; page: number; page_size: number }

export interface ModelEval {
  n: number
  n_fraud: number
  roc_auc: number
  pr_auc: number
  threshold: number
  flagged: number
  precision: number
  recall: number
  recall_at_top5pct: number
  total_cost?: number
  pr_curve?: [number, number][]
  roc_curve?: [number, number][]
}
export interface WeightGridRow {
  validation: { roc_auc: number; pr_auc: number; recall_at_top5pct: number }
  holdout: { roc_auc: number; pr_auc: number; recall_at_top5pct: number }
}
export interface ModelMetricsFull extends ModelMetrics {
  seed: number
  settings: { hybrid_ml_weight: number; hybrid_ml_weight_base: number; medium_target_recall: number; cost_investigation: number; fraud_loss_fraction: number }
  split: { train_rows: number; train_fraud: number; val_rows: number; val_fraud: number; split_date: string }
  threshold_policy: string
  validation_time_split: Record<string, ModelEval>
  holdout_live_health: Record<string, ModelEval>
  cv_train_period: Record<string, { roc_auc_mean: number; roc_auc_std: number; pr_auc_mean: number; pr_auc_std: number }>
  feature_importance: { feature: string; gain: number }[]
  feature_importance_base: { feature: string; gain: number }[]
  extended_model: { hybrid_ml_weight: number; weight_grid: Record<string, WeightGridRow>; weight_policy: string; medium_policy: string; ring_doctors: string[] }
}
export interface SweepPoint { t: number; flagged: number; tp: number; fp: number; fn: number; precision: number | null; recall: number; cost: number }
export interface Sweep {
  dataset: string
  n: number
  n_fraud: number
  cost_if_flag_nothing: number
  cost_investigation: number
  high: number
  medium: number
  ml_weight: number
  points: SweepPoint[]
}


// ---------------------------------------------------------------- uploads (Phase 8)
export interface UploadError { row: number; column: string; reason: string }
export interface UploadInfo {
  upload_id: string
  kind: 'batch' | 'single'
  file_name: string | null
  status: 'uploaded' | 'validated' | 'scored' | 'failed'
  stage: 'Uploaded' | 'Validated' | 'Scored' | 'Investigated' | 'Decision' | 'Failed'
  detail: string | null
  created_at: string
  created_by: string
  rows_total: number
  rows_accepted: number
  rows_rejected: number
  errors?: UploadError[]
  errors_total: number
  scored: number
  limited_data: number
  high: number
  medium: number
  low: number
  investigated: number
  decided: number
  progress: { uploaded: boolean; validated: boolean; scored: boolean; investigated: number; decided: number; total: number }
  claim_id?: string
}
export interface UploadedRow {
  claim_id: string
  upload_id: string
  row_number: number | null
  policy_number: string
  hospital_id: string
  procedure_code: string
  claim_amount: number
  submission_date: string
  rule_score: number | null
  ml_prob: number | null
  hybrid_score: number | null
  risk_band: RiskBand | null
  limited_data: boolean
  why?: string[]
  status: 'Validated' | 'Scored' | 'Investigated' | 'Decision'
  run_id: string | null
  run_status: RunStatus | null
  has_report?: boolean
}
export interface ReportHandoff {
  id: number
  run_id: string
  claim_id: string
  sent_to: string
  channel: 'app' | 'email'
  note: string
  sent_by: string
  sent_at: string
}
export interface EmailStatus {
  configured: boolean
  missing: string[]
  from: string | null
  allowed_domains: string[]
  max_recipients: number
}
export interface UploadSummary {
  upload_id: string
  text: string
  scored: number
  not_scored: number
  by_band: { High: number; Medium: number; Low: number }
  flagged_claims: number
  flagged_amount: number
  limited_data: number
  rejected_rows: number
  top_reasons: { reason: string; claims: number }[]
  top_claims: { claim_id: string; risk_band: RiskBand; hybrid_score: number; claim_amount: number | null; why: string[] }[]
}
export interface UploadSchema {
  columns: { name: string; required: boolean; type: string; description: string; example: string }[]
  limits: { spreadsheet_mb: number; document_mb: number; rows: number; documents_per_claim: number }
  document_types: string[]
  spreadsheet_formats: string[]
  document_formats: string[]
  defaults_for_unknown_policy: { policy_tenure_days: number; age_years: number; sum_insured: number; source: string }
}
export interface ClaimSummary {
  headline: string
  why_flagged: string[]
  check_next: string[]
  expected_range: string | null
  limited_data: string[]
  documents: string
  provider: string
  note: string | null
  generated_at: string
}
