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
}
export interface DocsResponse {
  claim_id: string
  documents: ClaimDocument[]
  mismatches: { document_id: string; doc_type: string; field_name: string; value: string; expected: string | number; severity: string; note: string }[]
  summary: { documents: number; fields: number; mismatches: number; uncertain: number; duplicates: number }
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
