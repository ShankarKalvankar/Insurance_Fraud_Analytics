import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api, qs } from '../lib/api'
import { dateTime } from '../lib/format'
import type { AuditRow, Paged } from '../lib/types'
import Pager from '../components/Pager'
import { ErrorBox, Spinner } from '../components/ui'

const PAGE = 50
const TYPES = [['', 'All events'], ['agent', 'Agent runs'], ['decision', 'Decisions'], ['alert', 'Alert acknowledgements'], ['setting', 'Settings'], ['live', 'Live replays'], ['auth', 'Sign-ins']]

const compact = (o: Record<string, unknown> | null) => (o ? JSON.stringify(o) : '')

export default function Audit() {
  const [params, setParams] = useSearchParams()
  const claim = params.get('claim_id') ?? ''
  const user = params.get('user') ?? ''
  const type = params.get('type') ?? ''
  const page = Number(params.get('page') ?? 1)
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params)
    if (v) p.set(k, v)
    else p.delete(k)
    if (k !== 'page') p.delete('page')
    setParams(p, { replace: true })
  }
  const [claimText, setClaimText] = useState(claim)
  useEffect(() => {
    if (claimText === claim) return
    const t = setTimeout(() => set('claim_id', claimText.trim()), 300)
    return () => clearTimeout(t)
  }) // eslint-disable-line react-hooks/exhaustive-deps

  const q = useQuery({
    queryKey: ['audit', claim, user, type, page],
    queryFn: () => api<Paged<AuditRow>>(`/audit${qs({ claim_id: claim, user, type, page, page_size: PAGE })}`),
  })
  const sel = 'rounded border border-slate-300 bg-white px-2 py-1 text-sm'
  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Audit log</h1>
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white p-3 text-sm shadow-sm">
        <input aria-label="Claim id" placeholder="Claim id" value={claimText} onChange={(e) => setClaimText(e.target.value)} className={sel} />
        <input aria-label="User" placeholder="User" value={user} onChange={(e) => set('user', e.target.value)} className={sel} />
        <select aria-label="Event type" value={type} onChange={(e) => set('type', e.target.value)} className={sel}>
          {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      {q.isPending && <Spinner />}
      {q.isError && <ErrorBox error={q.error} retry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <p className="rounded border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">No audit entries match.</p>}
      {q.data && q.data.items.length > 0 && (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500">
                <tr><th className="px-3 py-2">When</th><th>User</th><th>Action</th><th>Claim</th><th>Before → after</th><th>Detail</th></tr>
              </thead>
              <tbody>
                {q.data.items.map((r) => (
                  <tr key={r.id} className="border-t border-slate-100 align-top">
                    <td className="whitespace-nowrap px-3 py-1.5 tabular-nums">{dateTime(r.ts)}</td>
                    <td>{r.user}</td>
                    <td className="font-medium">{r.action}</td>
                    <td>{r.claim_id ? <Link className="text-sky-800 hover:underline" to={`/claims/${r.claim_id}`}>{r.claim_id}</Link> : '—'}</td>
                    <td className="max-w-xs break-words font-mono text-xs text-slate-600">{compact(r.before)}{r.before || r.after ? ' → ' : ''}{compact(r.after)}</td>
                    <td className="max-w-xs break-words text-slate-700">{r.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={page} pageSize={PAGE} total={q.data.total} onPage={(p) => set('page', String(p))} />
        </>
      )}
    </div>
  )
}
