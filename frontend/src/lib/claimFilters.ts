import { qs } from './api'

/** Everything the claims queue can filter/sort on. It lives in the URL so a view can be bookmarked or shared. */
export interface ClaimFilters {
  q: string
  risk: string[] // High, Medium, Low
  status: string[]
  lob: string[]
  hospital: string
  procedure: string
  from: string
  to: string
  alert: boolean
  sort: string
  order: 'asc' | 'desc'
}

export const DEFAULT_SORT = { sort: 'submission_date', order: 'desc' } as const

const list = (v: string | null) => (v ? v.split(',').filter(Boolean) : [])

export function parseFilters(p: URLSearchParams): ClaimFilters {
  return {
    q: p.get('q') ?? '',
    risk: list(p.get('risk')),
    status: list(p.get('status')),
    lob: list(p.get('lob')),
    hospital: p.get('hospital') ?? '',
    procedure: p.get('procedure') ?? '',
    from: p.get('from') ?? '',
    to: p.get('to') ?? '',
    alert: p.get('alert') === '1',
    sort: p.get('sort') ?? DEFAULT_SORT.sort,
    order: p.get('order') === 'asc' ? 'asc' : p.get('order') === 'desc' ? 'desc' : DEFAULT_SORT.order,
  }
}

/** Only non-default values go in the URL, so the clean URL means "no filters". */
export function toSearchParams(f: ClaimFilters): URLSearchParams {
  const p = new URLSearchParams()
  if (f.q) p.set('q', f.q)
  if (f.risk.length) p.set('risk', f.risk.join(','))
  if (f.status.length) p.set('status', f.status.join(','))
  if (f.lob.length) p.set('lob', f.lob.join(','))
  if (f.hospital) p.set('hospital', f.hospital)
  if (f.procedure) p.set('procedure', f.procedure)
  if (f.from) p.set('from', f.from)
  if (f.to) p.set('to', f.to)
  if (f.alert) p.set('alert', '1')
  if (f.sort !== DEFAULT_SORT.sort || f.order !== DEFAULT_SORT.order) {
    p.set('sort', f.sort)
    p.set('order', f.order)
  }
  return p
}

/** Query string for GET /api/claims (the backend's parameter names differ a little from the URL ones). */
export function apiQuery(f: ClaimFilters, page: number, pageSize: number): string {
  return qs({
    page,
    page_size: pageSize,
    sort: f.sort,
    order: f.order,
    q: f.q,
    risk_band: f.risk.join(','),
    status: f.status.join(','),
    lob: f.lob.join(','),
    hospital_id: f.hospital,
    procedure_code: f.procedure,
    date_from: f.from,
    date_to: f.to,
    has_alert: f.alert ? true : undefined,
  })
}

export const activeFilterCount = (f: ClaimFilters) =>
  [f.q, f.hospital, f.procedure, f.from, f.to].filter(Boolean).length +
  [f.risk, f.status, f.lob].filter((a) => a.length).length +
  (f.alert ? 1 : 0)
