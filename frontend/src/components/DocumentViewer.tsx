import { useEffect, useState } from 'react'
import { fetchBlobUrl } from '../lib/api'
import { dateTime, label, pct } from '../lib/format'
import type { ClaimDocument, DocField, DocsResponse } from '../lib/types'

const STATUS: Record<string, { text: string; row: string; badge: string }> = {
  match: { text: '✓ Match', row: '', badge: 'text-emerald-700' },
  mismatch: { text: '✕ Mismatch', row: 'bg-red-50', badge: 'font-semibold text-red-700' },
  uncertain: { text: '? Low confidence', row: 'bg-amber-50', badge: 'text-amber-700' },
  missing: { text: '– Missing', row: 'bg-slate-50', badge: 'text-slate-500' },
}

export function FieldRow({ f }: { f: DocField }) {
  const s = STATUS[f.status] ?? STATUS.match
  return (
    <tr className={`border-t border-slate-100 align-top ${s.row}`} data-status={f.status}>
      <td className="py-1.5 pl-2 pr-3">{label(f.field_name)}</td>
      <td className="pr-3 font-medium">{f.value ?? '—'}</td>
      <td className="pr-3 tabular-nums text-slate-500">{pct(f.confidence, 0)}</td>
      <td className={`pr-2 ${s.badge}`}>
        {s.text}{f.severity ? ` (${f.severity})` : ''}
        {f.note && <div className="text-xs font-normal text-slate-600">{f.note}</div>}
      </td>
    </tr>
  )
}

function Preview({ doc }: { doc: ClaimDocument }) {
  const [url, setUrl] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    let made: string | null = null
    if (!doc.file_exists) return
    fetchBlobUrl(doc.url)
      .then((u) => { made = u; if (live) setUrl(u); else URL.revokeObjectURL(u) })
      .catch((e) => live && setErr(e.message))
    return () => { live = false; if (made) URL.revokeObjectURL(made) }
  }, [doc.url, doc.file_exists])

  if (!doc.file_exists) return <p className="p-6 text-sm text-slate-500">The file for this document is missing on disk.</p>
  if (err) return <p role="alert" className="p-6 text-sm text-red-700">Could not load the file: {err}</p>
  if (!url) return <div className="skeleton h-64 w-full rounded-lg" role="status"><span className="sr-only">Loading document…</span></div>
  if (doc.mime_type === 'application/pdf')
    return <iframe title={doc.file_name} src={url} className="animate-fade-in h-[32rem] w-full rounded-lg border border-slate-200" />
  return (
    <a href={url} target="_blank" rel="noreferrer" title="Open full size">
      <img src={url} alt={`${doc.doc_type}: ${doc.file_name}`} className="animate-fade-in max-h-[32rem] w-full rounded-lg border border-slate-200 bg-slate-50 object-contain" />
    </a>
  )
}

export default function DocumentViewer({ data }: { data: DocsResponse }) {
  const [i, setI] = useState(0)
  const docs = data.documents
  const doc = docs[Math.min(i, docs.length - 1)]
  const { summary, mismatches } = data

  if (!docs.length) return <p className="text-sm text-slate-500">No documents were uploaded for this claim.</p>
  const unchecked = (doc.check_status === 'not_checked_mock' || doc.check_status === 'not_checked')
  return (
    <div className="space-y-3">
      {data.notice && (
        <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">⚠ {data.notice}</p>
      )}
      <div className="flex flex-wrap gap-2 text-xs">
        <span className="rounded-md bg-slate-100 px-2 py-1 font-medium text-slate-700 ring-1 ring-slate-200/70 ring-inset">{summary.documents} documents, {summary.fields} {data.not_checked ? 'fields read (none: not checked)' : 'OCR fields'}</span>
        <span className={`rounded-md px-2 py-1 font-medium ring-1 ring-inset ${summary.mismatches ? 'bg-red-50 text-red-700 ring-red-200' : 'bg-emerald-50 text-emerald-700 ring-emerald-200'}`}>{summary.mismatches} mismatch{summary.mismatches === 1 ? '' : 'es'}</span>
        <span className={`rounded-md px-2 py-1 font-medium ring-1 ring-inset ${summary.uncertain ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-slate-100 text-slate-700 ring-slate-200/70'}`}>{summary.uncertain} low confidence</span>
        {summary.duplicates > 0 && <span className="rounded-md bg-red-50 px-2 py-1 font-medium text-red-700 ring-1 ring-red-200 ring-inset">{summary.duplicates} duplicate file(s)</span>}
      </div>
      {mismatches.length > 0 && (
        <ul role="alert" className="space-y-1 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
          {mismatches.map((m) => (
            <li key={`${m.document_id}-${m.field_name}`}>
              <button className="text-left underline-offset-2 hover:underline" onClick={() => setI(docs.findIndex((d) => d.document_id === m.document_id))}>
                <strong>{m.doc_type}</strong>: {m.note} ({m.severity})
              </button>
            </li>
          ))}
        </ul>
      )}
      <div role="tablist" className="flex flex-wrap gap-1 border-b border-slate-200">
        {docs.map((d, k) => {
          const bad = d.fields.some((f) => f.status === 'mismatch')
          return (
            <button key={d.document_id} role="tab" aria-selected={k === i} onClick={() => setI(k)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors duration-200 ${k === i ? 'border-brand-600 text-slate-900' : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-800'}`}>
              {d.doc_type}{bad && <span className="ml-1 text-red-600" aria-label="has mismatch">●</span>}
            </button>
          )
        })}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <Preview key={doc.document_id} doc={doc} />
          <p className="mt-1 text-xs text-slate-500">{doc.file_name} · uploaded {dateTime(doc.uploaded_at)} by {doc.uploaded_by}
            {doc.duplicate_of && <span className="ml-1 font-medium text-red-700">· identical file to {doc.duplicate_of}</span>}</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-slate-200 text-left text-[11px] font-semibold tracking-wider text-slate-500 uppercase"><th className="py-2 pr-3 pl-2">Field</th><th className="pr-3">OCR value</th><th className="pr-3">Conf.</th><th>Check against claim</th></tr></thead>
            <tbody>{doc.fields.map((f) => <FieldRow key={f.field_name} f={f} />)}</tbody>
          </table>
          {doc.fields.length === 0 && (
            <p className="text-sm text-slate-500">
              {unchecked ? 'Not checked (mock provider): this file was not read.' : doc.check_status === 'failed' ? (doc.note ?? 'The automatic check failed; read this document by hand.') : 'No OCR fields for this document.'}
            </p>
          )}
        </div>
      </div>
    </div>
  )
}
