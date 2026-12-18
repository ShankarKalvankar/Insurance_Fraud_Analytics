import { useRef, useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, api, downloadFile } from '../lib/api'
import { dateTime } from '../lib/format'
import type { UploadError, UploadInfo, UploadSchema } from '../lib/types'
import ClaimPanel from '../components/ClaimPanel'
import UploadResults from '../components/UploadResults'
import { useToast } from '../components/toastContext'
import { Card, Empty, ErrorBox, PageHeader, Spinner } from '../components/ui'
import { IconUpload } from '../components/icons'

type Mode = 'batch' | 'single'
const input = 'field w-full'

function Templates() {
  const toast = useToast()
  const get = (path: string, name: string) => () => downloadFile(path, name).catch((e) => toast('error', e.message))
  const btn = 'btn btn-secondary btn-sm'
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="eyebrow mr-1">Start from</span>
      <button className={btn} onClick={get('/uploads/template?format=csv', 'claims_upload_template.csv')}>Template (CSV)</button>
      <button className={btn} onClick={get('/uploads/template?format=xlsx', 'claims_upload_template.xlsx')}>Template (Excel)</button>
      <button className={btn} onClick={get('/uploads/sample?kind=valid', 'upload_sample_claims.csv')}>Sample file</button>
      <button className={btn} onClick={get('/uploads/sample?kind=errors', 'upload_sample_with_errors.csv')}>Sample with mistakes</button>
    </div>
  )
}

function BatchForm({ schema, onDone }: { schema: UploadSchema; onDone: (id: string) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const ref = useRef<HTMLInputElement>(null)
  const max = schema.limits.spreadsheet_mb * 1024 * 1024

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!file) return setError('Choose a CSV or Excel file first')
    if (file.size > max) return setError(`The file is ${(file.size / 1e6).toFixed(1)} MB; the limit is ${schema.limits.spreadsheet_mb} MB`)
    setBusy(true)
    setError(null)
    try {
      const fd = new FormData()
      fd.append('file', file)
      const u = await api<UploadInfo>('/uploads/batch', { method: 'POST', body: fd })
      setFile(null)
      if (ref.current) ref.current.value = ''
      onDone(u.upload_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={submit} className="space-y-4">
      <Templates />
      <div className="flex flex-wrap items-center gap-3">
        <label className={`group flex min-w-72 flex-1 cursor-pointer items-center gap-4 rounded-xl border-2 border-dashed p-4 text-sm transition-colors duration-200 ${file ? 'border-blue-300 bg-blue-50/50' : 'border-slate-300 bg-slate-50/50 hover:border-slate-400 hover:bg-slate-50'}`}>
          <span aria-hidden="true" className={`grid h-10 w-10 shrink-0 place-items-center rounded-lg transition-colors ${file ? 'bg-blue-100 text-blue-700' : 'bg-white text-slate-500 ring-1 ring-slate-200 group-hover:text-slate-700'}`}><IconUpload /></span>
          <span className="min-w-0">
            <span className="block font-medium text-slate-800">Spreadsheet</span>
            <input ref={ref} type="file" accept=".csv,.xlsx" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setError(null) }}
              className="mt-1 block max-w-full text-xs text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-white file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-slate-700 file:shadow-xs file:ring-1 file:ring-slate-200 hover:file:bg-slate-50" />
          </span>
        </label>
        <button type="submit" disabled={busy || !file} className="btn btn-primary px-4 py-2">
          {busy && <span aria-hidden="true" className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />}
          {busy ? 'Uploading…' : 'Upload and score'}
        </button>
      </div>
      <p className="text-xs text-slate-500">
        CSV or XLSX, up to {schema.limits.spreadsheet_mb} MB and {schema.limits.rows.toLocaleString('en-IN')} rows. Required columns: {schema.columns.filter((c) => c.required).map((c) => c.name).join(', ')}. Dates are YYYY-MM-DD. Formulas are not accepted.
      </p>
      {error && <p role="alert" className="animate-slide-down rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">The file was not accepted: {error}</p>}
    </form>
  )
}

interface Picked { file: File; type: string }

function SingleForm({ schema, onDone }: { schema: UploadSchema; onDone: (id: string, claimId: string) => void }) {
  const [vals, setVals] = useState<Record<string, string>>({})
  const [picked, setPicked] = useState<Picked[]>([])
  const [errs, setErrs] = useState<Record<string, string>>({})
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const maxDoc = schema.limits.document_mb * 1024 * 1024

  function pick(files: FileList | null) {
    const list = Array.from(files ?? [])
    if (list.length > schema.limits.documents_per_claim) return setMsg(`At most ${schema.limits.documents_per_claim} documents per claim`)
    const big = list.find((f) => f.size > maxDoc)
    if (big) return setMsg(`${big.name} is larger than ${schema.limits.document_mb} MB`)
    setMsg(null)
    setPicked(list.map((file) => ({ file, type: picked.find((p) => p.file.name === file.name)?.type ?? 'Other' })))
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    const missing = schema.columns.filter((c) => c.required && !vals[c.name]?.trim())
    if (missing.length) {
      setErrs(Object.fromEntries(missing.map((c) => [c.name, 'required value is missing'])))
      return setMsg(`Fill in: ${missing.map((c) => c.name).join(', ')}`)
    }
    setBusy(true)
    setErrs({})
    setMsg(null)
    try {
      const fd = new FormData()
      for (const [k, v] of Object.entries(vals)) if (v.trim()) fd.append(k, v.trim())
      picked.forEach((p) => { fd.append('documents', p.file); fd.append('doc_types', p.type) })
      const u = await api<UploadInfo>('/uploads/claims', { method: 'POST', body: fd })
      setVals({})
      setPicked([])
      onDone(u.upload_id, u.claim_id ?? '')
    } catch (err) {
      const body = err instanceof ApiError ? (err.body as { errors?: UploadError[] } | undefined) : undefined
      if (body?.errors) setErrs(Object.fromEntries(body.errors.map((x) => [x.column, x.reason])))
      setMsg(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <div className="grid gap-x-4 gap-y-3 md:grid-cols-2 lg:grid-cols-3">
        {schema.columns.map((c) => {
          const id = `f-${c.name}`
          const isDate = c.type === 'date' || c.type === 'datetime'
          return (
            <div key={c.name}>
              <label htmlFor={id} className="label block first-letter:uppercase">{c.name.replace(/_/g, ' ')}{c.required && <span aria-hidden="true" className="text-red-600"> *</span>}</label>
              <input id={id} name={c.name} type={isDate ? 'date' : 'text'} inputMode={c.type === 'amount' ? 'decimal' : undefined}
                placeholder={isDate ? undefined : c.example} required={c.required} aria-required={c.required} aria-invalid={!!errs[c.name]} aria-describedby={`${id}-help`}
                value={vals[c.name] ?? ''} onChange={(e) => setVals({ ...vals, [c.name]: e.target.value })} className={`${input} mt-1 ${errs[c.name] ? 'border-red-400 focus:border-red-500 focus:ring-red-500/20' : ''}`} />
              <p id={`${id}-help`} className="mt-0.5 text-xs text-slate-500">{errs[c.name] ? <span role="alert" className="text-red-700">✕ {errs[c.name]}</span> : c.description}</p>
            </div>
          )
        })}
      </div>
      <fieldset className="space-y-2 rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/50 p-4">
        <legend className="px-1 text-sm font-medium text-slate-700">Documents (optional)</legend>
        <input type="file" multiple accept=".pdf,.png,.jpg,.jpeg" aria-label="Documents" onChange={(e) => pick(e.target.files)}
          className="text-xs text-slate-600 file:mr-3 file:rounded-md file:border-0 file:bg-white file:px-2.5 file:py-1 file:text-xs file:font-medium file:text-slate-700 file:shadow-xs file:ring-1 file:ring-slate-200 hover:file:bg-slate-50" />
        <p className="text-xs text-slate-500">PDF, PNG or JPG, up to {schema.limits.document_mb} MB each, at most {schema.limits.documents_per_claim}: itemized bill, discharge summary, diagnostic report.</p>
        {picked.map((p, i) => (
          <div key={p.file.name} className="animate-fade-in flex flex-wrap items-center gap-2 rounded-lg bg-white px-2.5 py-1.5 text-sm ring-1 ring-slate-200">
            <span className="min-w-0 truncate text-slate-700">{p.file.name}</span>
            <select aria-label={`Type of ${p.file.name}`} value={p.type} onChange={(e) => setPicked(picked.map((x, j) => (j === i ? { ...x, type: e.target.value } : x)))} className="field ml-auto px-1.5 py-0.5 text-xs">
              {schema.document_types.map((t) => <option key={t}>{t}</option>)}
            </select>
          </div>
        ))}
      </fieldset>
      {msg && <p role="alert" className="animate-slide-down rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">{msg}</p>}
      <button type="submit" disabled={busy} className="btn btn-primary px-4 py-2">{busy ? 'Uploading…' : 'Submit claim'}</button>
    </form>
  )
}

function DeleteCell({ u, onDeleted }: { u: UploadInfo; onDeleted: (id: string) => void }) {
  const toast = useToast()
  const [ask, setAsk] = useState(false)
  const [busy, setBusy] = useState(false)
  const what = u.kind === 'single' ? 'this single claim' : u.file_name
  async function remove() {
    setBusy(true)
    try {
      await api(`/uploads/${u.upload_id}`, { method: 'DELETE' })
      toast('ok', 'Upload deleted.')
      onDeleted(u.upload_id)
    } catch (err) {
      toast('error', err instanceof Error ? err.message : 'Could not delete the upload')
      setAsk(false)
    } finally {
      setBusy(false)
    }
  }
  const btn = 'btn btn-sm'
  if (!ask) return <button onClick={() => setAsk(true)} aria-label={`Delete ${what}`} className={`${btn} btn-danger-outline`}>Delete</button>
  return (
    <span role="group" aria-label={`Confirm delete ${what}`} className="animate-scale-in inline-flex gap-1">
      <button onClick={remove} disabled={busy} className={`${btn} btn-danger`}>{busy ? 'Deleting…' : 'Confirm'}</button>
      <button onClick={() => setAsk(false)} disabled={busy} className={`${btn} btn-secondary`}>Cancel</button>
    </span>
  )
}

function History({ selected, onSelect, onDeleted }: { selected: string | null; onSelect: (id: string) => void; onDeleted: (id: string) => void }) {
  const q = useQuery({ queryKey: ['uploads', 'list'], queryFn: () => api<{ items: UploadInfo[]; total: number }>('/uploads?page_size=25'), refetchInterval: 5000 })
  if (q.isPending) return <div className="p-5"><Spinner rows={3} text="Loading upload history…" /></div>
  if (q.isError) return <div className="p-5"><ErrorBox error={q.error} retry={() => q.refetch()} /></div>
  if (!q.data.items.length) return <div className="p-5"><Empty title="No uploads yet.">Upload the sample file to see claims scored here.</Empty></div>
  return (
    <div className="overflow-x-auto">
      <table className="data-table">
        <thead>
          <tr><th>When</th><th>Source</th><th>Stage</th><th className="text-right">Accepted</th><th className="text-right">Rejected</th><th className="text-right">▲ High</th><th className="text-right">◆ Medium</th><th className="text-right">● Low</th><th className="text-right">Limited</th><th className="text-right">Delete</th></tr>
        </thead>
        <tbody>
          {q.data.items.map((u) => (
            <tr key={u.upload_id} className={selected === u.upload_id ? 'bg-blue-50 shadow-[inset_3px_0_0_var(--color-brand-600)]' : ''}>
              <td className="whitespace-nowrap text-slate-600">{dateTime(u.created_at)}</td>
              <td><button onClick={() => onSelect(u.upload_id)} aria-pressed={selected === u.upload_id} className="link text-left">{u.kind === 'single' ? 'Single claim' : u.file_name}</button> <span className="font-mono text-[11px] text-slate-500">{u.upload_id}</span></td>
              <td>{u.stage}</td>
              <td className="text-right tabular-nums">{u.rows_accepted}</td>
              <td className={`text-right tabular-nums ${u.rows_rejected ? 'font-medium text-red-700' : ''}`}>{u.rows_rejected}</td>
              <td className="text-right tabular-nums">{u.high}</td>
              <td className="text-right tabular-nums">{u.medium}</td>
              <td className="text-right tabular-nums">{u.low}</td>
              <td className="text-right tabular-nums">{u.limited_data}</td>
              <td className="text-right whitespace-nowrap"><DeleteCell u={u} onDeleted={onDeleted} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function Upload() {
  const qc = useQueryClient()
  const toast = useToast()
  const [mode, setMode] = useState<Mode>('batch')
  const [selected, setSelected] = useState<string | null>(null)
  const [panel, setPanel] = useState<string | null>(null)
  const schema = useQuery({ queryKey: ['upload-schema'], queryFn: () => api<UploadSchema>('/uploads/schema'), staleTime: 300_000 })

  const done = (id: string, claimId?: string) => {
    setSelected(id)
    void qc.invalidateQueries({ queryKey: ['uploads'] })
    toast('ok', 'Uploaded. Validating and scoring…')
    if (claimId) setPanel(claimId)
  }
  const deleted = (id: string) => {
    if (selected === id) { setSelected(null); setPanel(null) }
    void qc.invalidateQueries({ queryKey: ['uploads'] })
  }
  const tab = (m: Mode) => `-mb-px border-b-2 px-4 py-2.5 text-sm font-medium transition-colors duration-200 ${mode === m ? 'border-brand-600 text-slate-900' : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-800'}`

  return (
    <div className="space-y-6">
      <PageHeader title="Upload claims" description="New claims are scored with the same model and rules as the warehouse claims, then explained. They stay in the app's own storage: they are never written to the warehouse." />
      <Card>
        <div role="tablist" aria-label="Upload mode" className="-mx-5 -mt-5 mb-5 flex gap-1 border-b border-slate-200 px-3">
          <button role="tab" aria-selected={mode === 'batch'} className={tab('batch')} onClick={() => setMode('batch')}>Batch (CSV or Excel)</button>
          <button role="tab" aria-selected={mode === 'single'} className={tab('single')} onClick={() => setMode('single')}>Single claim</button>
        </div>
        {schema.isPending && <Spinner rows={2} text="Loading the upload form…" />}
        {schema.isError && <ErrorBox error={schema.error} retry={() => schema.refetch()} />}
        {schema.data && mode === 'batch' && <BatchForm schema={schema.data} onDone={(id) => done(id)} />}
        {schema.data && mode === 'single' && <SingleForm schema={schema.data} onDone={done} />}
        {schema.data && <p className="mt-3 text-xs text-slate-500">If the policy is not in the warehouse, nothing is guessed silently: documented defaults are used (policy age {Math.round(schema.data.defaults_for_unknown_policy.policy_tenure_days).toLocaleString('en-IN')} days, age {schema.data.defaults_for_unknown_policy.age_years}, sum insured {schema.data.defaults_for_unknown_policy.sum_insured.toLocaleString('en-IN')}) and the claim is marked “limited data” with the reason.</p>}
      </Card>

      {selected && <UploadResults key={selected} uploadId={selected} onOpen={setPanel} selected={panel} />}

      <Card title="Upload history" subtitle="Click a file to see its claims; Delete removes an upload that has no recorded decision." bodyClassName="p-0"><History selected={selected} onSelect={setSelected} onDeleted={deleted} /></Card>
      {panel && <ClaimPanel claimId={panel} onClose={() => setPanel(null)} />}
    </div>
  )
}
