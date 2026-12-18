import { useEffect, useMemo, useRef, useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'
import { activeFilterCount, apiQuery, parseFilters, toSearchParams, type ClaimFilters } from '../lib/claimFilters'
import { num, rupees, shortDate } from '../lib/format'
import type { ClaimRow, Overview, Page } from '../lib/types'
import { Empty, ErrorBox, PageHeader, RiskBadge } from '../components/ui'
import { IconSearch } from '../components/icons'
import ClaimPanel from '../components/ClaimPanel'

const PAGE_SIZE = 200
const ROW_H = 40
const BANDS = ['High', 'Medium', 'Low']
const STATUSES = ['Submitted', 'Under Review', 'Approved', 'Settled', 'Rejected']
const LOBS = ['Health', 'Motor', 'Fire']

interface Col { key: string; title: string; width: string; sort?: string; right?: boolean; cell: (r: ClaimRow) => React.ReactNode }

const COLS: Col[] = [
  { key: 'id', title: 'Claim', width: '10rem', sort: 'claim_id', cell: (r) => <span className="font-medium text-slate-900">{r.claim_id}</span> },
  { key: 'lob', title: 'Line', width: '4.5rem', sort: 'lob', cell: (r) => r.lob },
  { key: 'date', title: 'Submitted', width: '6.5rem', sort: 'submission_date', cell: (r) => shortDate(r.submission_date) },
  { key: 'hosp', title: 'Hospital', width: '5.5rem', sort: 'hospital_id', cell: (r) => (r.hospital_id ? `${r.hospital_id}${r.hospital_on_watchlist ? ' ⚑' : ''}` : '—') },
  { key: 'proc', title: 'Procedure', width: '11rem', sort: 'procedure_code', cell: (r) => <span className="truncate">{r.procedure_desc ?? '—'}</span> },
  { key: 'amt', title: 'Amount', width: '7.5rem', sort: 'claim_amount', right: true, cell: (r) => rupees(r.claim_amount) },
  { key: 'rule', title: 'Rules', width: '4.5rem', sort: 'rule_score', right: true, cell: (r) => num(r.rule_score) },
  { key: 'ml', title: 'ML prob', width: '5rem', sort: 'ml_prob', right: true, cell: (r) => (r.ml_prob == null ? '—' : r.ml_prob.toFixed(3)) },
  { key: 'hyb', title: 'Hybrid', width: '5rem', sort: 'hybrid_score', right: true, cell: (r) => num(r.hybrid_score, 1) },
  { key: 'band', title: 'Risk', width: '6.5rem', sort: 'risk_band', cell: (r) => <RiskBadge band={r.risk_band} /> },
  { key: 'status', title: 'Status', width: '7rem', sort: 'claim_status', cell: (r) => r.claim_status },
  { key: 'alerts', title: 'Alerts', width: '4rem', sort: 'alert_count', right: true, cell: (r) => (r.alert_count ? <span className="inline-grid h-5 min-w-5 place-items-center rounded-full bg-amber-100 px-1.5 text-[11px] font-semibold text-amber-800">{r.alert_count}</span> : '') },
]
const GRID = COLS.map((c) => c.width).join(' ')
const MIN_W = `calc(${COLS.map((c) => c.width).join(' + ')} + 2rem)`

export default function Claims() {
  const [params, setParams] = useSearchParams()
  const f = useMemo(() => parseFilters(params), [params])
  const [panel, setPanel] = useState<string | null>(null) // the claim open in the right-side panel
  const scrollRef = useRef<HTMLDivElement>(null)

  const update = (patch: Partial<ClaimFilters>) => setParams(toSearchParams({ ...f, ...patch }), { replace: true })
  const filterKey = params.toString()

  // Page 1 gives the total; further pages are fetched only when their rows scroll into view.
  const first = useQuery({ queryKey: ['claims', filterKey, 1], queryFn: () => api<Page<ClaimRow>>(`/claims${apiQuery(f, 1, PAGE_SIZE)}`), placeholderData: (p) => p })
  const total = first.data?.total ?? 0

  // oxlint-disable-next-line react/incompatible-library -- TanStack Virtual's API is not memoisable; nothing here is memoised on it
  const virt = useVirtualizer({ count: total, getScrollElement: () => scrollRef.current, estimateSize: () => ROW_H, overscan: 12 })
  const items = virt.getVirtualItems()
  const pagesNeeded = useMemo(() => {
    const s = new Set<number>()
    for (const it of items) s.add(Math.floor(it.index / PAGE_SIZE) + 1)
    s.delete(1)
    return [...s].sort((a, b) => a - b)
  }, [items])
  const more = useQueries({
    queries: pagesNeeded.map((p) => ({ queryKey: ['claims', filterKey, p], queryFn: () => api<Page<ClaimRow>>(`/claims${apiQuery(f, p, PAGE_SIZE)}`) })),
  })
  const pageData = new Map<number, ClaimRow[]>()
  if (first.data) pageData.set(1, first.data.items)
  pagesNeeded.forEach((p, i) => { const d = more[i]?.data; if (d) pageData.set(p, d.items) })
  const rowAt = (i: number) => pageData.get(Math.floor(i / PAGE_SIZE) + 1)?.[i % PAGE_SIZE]

  // new filters/sort -> back to the top
  useEffect(() => { virt.scrollToOffset(0) }, [filterKey]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggleSort = (key: string) =>
    update(f.sort === key ? { order: f.order === 'asc' ? 'desc' : 'asc' } : { sort: key, order: 'desc' })

  return (
    <div className="space-y-4">
      <PageHeader title="Claims queue" description="Every claim with its scores, newest first. Filter, sort by any column, and open a claim to see why it was scored that way."
        actions={
          <span className="inline-flex items-center gap-2 rounded-full bg-white px-3 py-1 text-sm text-slate-600 shadow-xs ring-1 ring-slate-200" aria-live="polite">
            {first.isFetching && <span aria-hidden="true" className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-brand-600" />}
            {first.isPending ? 'Loading…' : `${num(total)} claim${total === 1 ? '' : 's'}`}
            {first.isFetching && !first.isPending ? ' · updating…' : ''}
          </span>
        } />
      <Filters f={f} update={update} onClear={() => setParams({}, { replace: true })} />
      {first.isError && <ErrorBox error={first.error} retry={() => first.refetch()} />}
      <div className="table-wrap">
        <div style={{ minWidth: MIN_W }}>
          <div role="row" className="grid gap-x-2 border-b border-slate-200 bg-slate-50/80 px-4 py-2.5 text-[11px] font-semibold tracking-wider text-slate-500 uppercase" style={{ gridTemplateColumns: GRID }}>
            {COLS.map((c) => (
              <button key={c.key} onClick={() => c.sort && toggleSort(c.sort)} aria-sort={c.sort === f.sort ? (f.order === 'asc' ? 'ascending' : 'descending') : undefined}
                className={`truncate tracking-wider uppercase transition-colors hover:text-slate-900 ${c.sort === f.sort ? 'text-slate-900' : ''} ${c.right ? 'text-right' : 'text-left'}`}>
                {c.title}{c.sort === f.sort ? (f.order === 'asc' ? ' ▲' : ' ▼') : ''}
              </button>
            ))}
          </div>
          <div ref={scrollRef} className="h-[calc(100vh-21.5rem)] min-h-80 overflow-y-auto" role="table" aria-rowcount={total}>
            {!first.isPending && total === 0 && <div className="p-6"><Empty title="No claims match these filters.">Remove a filter, or reset them all.</Empty></div>}
            <div style={{ height: virt.getTotalSize(), position: 'relative' }}>
              {items.map((it) => {
                const r = rowAt(it.index)
                return (
                  <div key={it.key} role="row" aria-rowindex={it.index + 1} tabIndex={r ? 0 : -1}
                    aria-selected={!!r && panel === r.claim_id}
                    onClick={() => r && setPanel(r.claim_id)}
                    onKeyDown={(e) => { if (r && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); setPanel(r.claim_id) } }}
                    className={`absolute left-0 grid w-full items-center gap-x-2 border-b border-slate-100 px-4 text-sm text-slate-700 transition-colors duration-150 ${r ? 'cursor-pointer hover:bg-slate-50 focus:bg-blue-50/60 focus:outline-none' : ''} ${r && panel === r.claim_id ? 'bg-blue-50 shadow-[inset_3px_0_0_var(--color-brand-600)]' : ''}`}
                    style={{ height: ROW_H, transform: `translateY(${it.start}px)`, gridTemplateColumns: GRID }}>
                    {r ? COLS.map((c) => <div key={c.key} role="cell" className={`truncate ${c.right ? 'text-right tabular-nums' : ''}`}>{c.cell(r)}</div>)
                       : <div className="skeleton col-span-full h-3" />}
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      </div>
      <p className="text-xs text-slate-500">⚑ = hospital on the fraud watchlist. Only health claims are scored; Motor and Fire show “Not scored”. Click a row, or press Enter on it, to open the claim in a side panel (Esc closes it).</p>
      {panel && <ClaimPanel claimId={panel} onClose={() => setPanel(null)} />}
    </div>
  )
}

function Filters({ f, update, onClear }: { f: ClaimFilters; update: (p: Partial<ClaimFilters>) => void; onClear: () => void }) {
  const ov = useQuery({ queryKey: ['overview'], queryFn: () => api<Overview>('/overview') })
  // search box keeps its own text and writes to the URL after a short pause
  const [draft, setDraft] = useState<string | null>(null) // null = not typing, show the URL value
  const text = draft ?? f.q
  useEffect(() => {
    if (draft === null) return
    const t = setTimeout(() => {
      update({ q: draft })
      setDraft(null)
    }, 300)
    return () => clearTimeout(t)
  }) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (key: 'risk' | 'status' | 'lob', v: string) =>
    update({ [key]: f[key].includes(v) ? f[key].filter((x) => x !== v) : [...f[key], v] })
  const n = activeFilterCount(f)
  const sel = 'field'

  return (
    <div className="space-y-3 rounded-xl border border-slate-200/80 bg-white p-4 shadow-card">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative">
          <IconSearch className="pointer-events-none absolute top-1/2 left-2.5 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input type="search" aria-label="Search" placeholder="Search claim, policy or claimant" value={text} onChange={(e) => setDraft(e.target.value)} className={`${sel} w-72 pl-8`} />
        </div>
        <select aria-label="Hospital" value={f.hospital} onChange={(e) => update({ hospital: e.target.value })} className={sel}>
          <option value="">All hospitals</option>
          {ov.data?.by_hospital.map((h) => <option key={h.hospital_id} value={h.hospital_id}>{h.hospital_id} · {h.hospital_name}</option>)}
        </select>
        <select aria-label="Procedure" value={f.procedure} onChange={(e) => update({ procedure: e.target.value })} className={sel}>
          <option value="">All procedures</option>
          {ov.data?.by_procedure.map((p) => <option key={p.procedure_code} value={p.procedure_code}>{p.procedure_desc}</option>)}
        </select>
        <label className="flex items-center gap-1.5 text-sm text-slate-600">From <input type="date" value={f.from} onChange={(e) => update({ from: e.target.value })} className={sel} /></label>
        <label className="flex items-center gap-1.5 text-sm text-slate-600">To <input type="date" value={f.to} onChange={(e) => update({ to: e.target.value })} className={sel} /></label>
        <label className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-50"><input type="checkbox" className="h-4 w-4 rounded accent-brand-600" checked={f.alert} onChange={(e) => update({ alert: e.target.checked })} /> Has alert</label>
        {n > 0 && <button onClick={onClear} className="btn btn-ghost btn-sm animate-fade-in ml-auto text-blue-700">Clear {n} filter{n > 1 ? 's' : ''}</button>}
      </div>
      <div className="flex flex-wrap gap-x-8 gap-y-2 border-t border-slate-100 pt-3">
        <Chips label="Risk" options={BANDS} value={f.risk} onToggle={(v) => toggle('risk', v)} />
        <Chips label="Status" options={STATUSES} value={f.status} onToggle={(v) => toggle('status', v)} />
        <Chips label="Line" options={LOBS} value={f.lob} onToggle={(v) => toggle('lob', v)} />
      </div>
    </div>
  )
}

function Chips({ label, options, value, onToggle }: { label: string; options: string[]; value: string[]; onToggle: (v: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={label}>
      <span className="eyebrow mr-1">{label}</span>
      {options.map((o) => (
        <button key={o} aria-pressed={value.includes(o)} onClick={() => onToggle(o)}
          className={`rounded-full border px-2.5 py-0.5 text-xs font-medium transition-all duration-150 active:scale-95 ${value.includes(o) ? 'border-blue-300 bg-blue-50 text-blue-700 shadow-xs' : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:text-slate-900'}`}>
          {o}
        </button>
      ))}
    </div>
  )
}
