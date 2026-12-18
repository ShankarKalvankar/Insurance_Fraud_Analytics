import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, downloadFile } from '../lib/api'
import { dateTime } from '../lib/format'
import type { EmailStatus, ReportHandoff } from '../lib/types'
import Markdown from './Markdown'
import { useToast } from './toastContext'
import { Card } from './ui'

const btn = 'rounded border border-slate-300 bg-white px-2 py-1 text-xs hover:bg-slate-100 disabled:opacity-50'
const OTHER = '__other__'

type How = 'app' | 'email'
/** Split what the analyst typed into addresses (commas, semicolons, spaces or new lines). The server checks each one. */
const splitAddresses = (text: string) => text.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean)

function SendForm({ runId, claimId, onSent, onCancel }: { runId: string; claimId: string; onSent: () => void; onCancel: () => void }) {
  const toast = useToast()
  const rec = useQuery({ queryKey: ['report-recipients'], queryFn: () => api<{ recipients: string[] }>('/reports/recipients'), staleTime: 600_000 })
  const mail = useQuery({ queryKey: ['email-status'], queryFn: () => api<EmailStatus>('/reports/email-status'), staleTime: 60_000 })
  const [how, setHow] = useState<How>('app')
  const [pick, setPick] = useState('')
  const [other, setOther] = useState('')
  const [emails, setEmails] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const to = (pick === OTHER ? other : pick).trim()
  const addrs = splitAddresses(emails)
  const emailOn = !!mail.data?.configured
  const ready = how === 'app' ? to.length >= 2 : emailOn && addrs.length > 0

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready) return
    setBusy(true)
    setError(null)
    try {
      if (how === 'app') {
        await api(`/runs/${runId}/handoffs`, { method: 'POST', body: JSON.stringify({ to, note: note.trim() }) })
        toast('ok', `Report for ${claimId} sent to ${to}.`)
      } else {
        await api(`/runs/${runId}/email`, { method: 'POST', body: JSON.stringify({ to: addrs, note: note.trim() }) })
        toast('ok', `Report for ${claimId} emailed to ${addrs.join(', ')}.`)
      }
      onSent()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send the report')
    } finally {
      setBusy(false)
    }
  }
  const tab = (h: How) => `rounded px-2 py-0.5 text-xs ${how === h ? 'bg-slate-900 text-white' : 'border border-slate-300 bg-white'}`
  return (
    <form onSubmit={submit} aria-label="Send report" className="space-y-2 rounded border border-slate-200 bg-slate-50 p-2 text-sm">
      <fieldset className="flex flex-wrap items-center gap-2">
        <legend className="sr-only">How to send</legend>
        <label className={tab('app')}><input type="radio" name="how" value="app" checked={how === 'app'} onChange={() => setHow('app')} className="sr-only" />Inside the app</label>
        <label className={`${tab('email')} ${emailOn ? '' : 'opacity-60'}`}><input type="radio" name="how" value="email" checked={how === 'email'} onChange={() => setHow('email')} className="sr-only" />By email</label>
      </fieldset>

      {how === 'app' && (
        <>
          <label className="block">Send to
            <select value={pick} onChange={(e) => setPick(e.target.value)} className="ml-2 rounded border border-slate-300 bg-white px-1 py-0.5 text-sm">
              <option value="">Choose…</option>
              {(rec.data?.recipients ?? []).map((r) => <option key={r} value={r}>{r}</option>)}
              <option value={OTHER}>Someone else…</option>
            </select>
          </label>
          {pick === OTHER && (
            <label className="block">Name or team
              <input value={other} maxLength={80} onChange={(e) => setOther(e.target.value)} className="ml-2 rounded border border-slate-300 bg-white px-1 py-0.5 text-sm" />
            </label>
          )}
          <p className="text-xs text-slate-500">Recorded on the claim's timeline and in the audit log. No email is sent.</p>
        </>
      )}

      {how === 'email' && !emailOn && (
        <p role="note" className="rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900">
          Email is not set up on the server yet. Add {mail.data?.missing.join(' and ') || 'the SMTP settings'} to .env (see .env.example) and restart the API. You can still send it inside the app.
        </p>
      )}
      {how === 'email' && emailOn && (
        <>
          <label className="block">Email addresses
            <input value={emails} onChange={(e) => setEmails(e.target.value)} placeholder="name@company.example, other@company.example" className="mt-1 block w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-sm" />
          </label>
          <p className="text-xs text-slate-500">
            Up to {mail.data!.max_recipients}, separated by commas. The PDF is attached{mail.data!.from ? `; sent from ${mail.data!.from}` : ''}.
            {mail.data!.allowed_domains.length > 0 && ` Only ${mail.data!.allowed_domains.join(', ')} addresses.`}
          </p>
          <p className="text-xs text-amber-800">The report holds claim details and names: send it only to people allowed to see them.</p>
        </>
      )}

      <label className="block">Note (optional)
        <textarea value={note} maxLength={1000} rows={2} onChange={(e) => setNote(e.target.value)} className="mt-1 block w-full rounded border border-slate-300 bg-white px-1 py-0.5 text-sm" />
      </label>
      {error && <p role="alert" className="rounded border border-red-200 bg-red-50 p-2 text-xs text-red-900">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={busy || !ready} className="rounded bg-slate-900 px-3 py-1 text-xs font-medium text-white disabled:opacity-50">{busy ? 'Sending…' : how === 'email' ? 'Send email' : 'Send'}</button>
        <button type="button" onClick={onCancel} className={btn}>Cancel</button>
      </div>
    </form>
  )
}

/** The case report, kept with its claim: closed by default, with View, Download PDF and Send (inside the app). */
export default function ReportCard({ runId, claimId, report, defaultOpen = false }: { runId: string; claimId: string; report: string; defaultOpen?: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [open, setOpen] = useState(defaultOpen)
  const [sending, setSending] = useState(false)
  const sent = useQuery({ queryKey: ['report-handoffs', runId], queryFn: () => api<{ items: ReportHandoff[] }>(`/runs/${runId}/handoffs`) })
  const download = () => downloadFile(`/runs/${runId}/report.pdf`, `case_report_${claimId}_${runId}.pdf`).catch((e) => toast('error', e.message))
  const afterSend = () => {
    setSending(false)
    for (const k of ['report-handoffs', 'claim-events', 'reports-sent']) void qc.invalidateQueries({ queryKey: [k] })
  }
  return (
    <Card
      title="Case report"
      right={
        <div className="flex flex-wrap gap-1">
          <button className={btn} aria-expanded={open} aria-controls={`report-${runId}`} onClick={() => setOpen(!open)}>{open ? 'Hide report' : 'View report'}</button>
          <button className={btn} onClick={download}>Download PDF</button>
          <button className={btn} aria-expanded={sending} onClick={() => setSending(!sending)}>Send</button>
        </div>
      }
    >
      <div className="space-y-2">
        {!open && <p className="text-sm text-slate-600">The report for {claimId} is ready. View it here, download it as a PDF, or send it (inside the app or by email).</p>}
        {sending && <SendForm runId={runId} claimId={claimId} onSent={afterSend} onCancel={() => setSending(false)} />}
        {sent.data && sent.data.items.length > 0 && (
          <ul aria-label="Sent" className="space-y-0.5 text-xs text-slate-600">
            {sent.data.items.map((h) => (
              <li key={h.id}>{h.channel === 'email' ? '✉ Emailed to' : '✓ Sent to'} <strong>{h.sent_to}</strong> by {h.sent_by}, {dateTime(h.sent_at)}{h.note ? `: ${h.note}` : ''}</li>
            ))}
          </ul>
        )}
        {open && <div id={`report-${runId}`}><Markdown text={report} /></div>}
      </div>
    </Card>
  )
}
