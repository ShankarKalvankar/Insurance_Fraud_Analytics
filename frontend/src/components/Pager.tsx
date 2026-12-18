export default function Pager({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const from = total ? (page - 1) * pageSize + 1 : 0
  const to = Math.min(total, page * pageSize)
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-slate-600">
      <span>{total.toLocaleString('en-IN')} total{total > pageSize ? <span className="text-slate-400"> · showing {from.toLocaleString('en-IN')}–{to.toLocaleString('en-IN')}</span> : null}</span>
      <div className="flex items-center gap-2">
        <button disabled={page <= 1} onClick={() => onPage(page - 1)} className="btn btn-secondary btn-sm">Previous</button>
        <span className="tabular-nums">Page {page} of {pages}</span>
        <button disabled={page >= pages} onClick={() => onPage(page + 1)} className="btn btn-secondary btn-sm">Next</button>
      </div>
    </div>
  )
}
