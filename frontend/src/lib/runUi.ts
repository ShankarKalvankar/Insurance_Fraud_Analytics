import type { Run } from './types'

export const NODES = ['score', 'enrich', 'doc_check', 'investigate', 'approve', 'report'] as const

export const ACTION_LABEL: Record<string, string> = {
  clear: 'Clear',
  request_documents: 'Request documents',
  hold: 'Hold',
  refer_to_siu: 'Refer to SIU',
  no_action: 'No action (recommendation rejected)',
}

export const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

export function duration(r: Run): string {
  if (!r.finished_at) return r.status === 'running' || r.status === 'waiting_for_approval' ? 'in progress' : '—'
  const s = (Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000
  return s < 120 ? `${s.toFixed(1)}s` : `${Math.round(s / 60)} min`
}
