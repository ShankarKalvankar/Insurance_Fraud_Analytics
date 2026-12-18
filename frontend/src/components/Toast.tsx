import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { IconCheckCircle, IconClose, IconWarning } from './icons'
import { ToastCtx, type ToastKind } from './toastContext'

interface Item { id: number; kind: ToastKind; text: string; ms: number }

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([])
  const dismiss = useCallback((id: number) => setItems((p) => p.filter((i) => i.id !== id)), [])
  const toast = useCallback((kind: ToastKind, text: string) => {
    const id = Date.now() + Math.random()
    const ms = kind === 'error' ? 8000 : 4000
    setItems((p) => [...p, { id, kind, text, ms }])
    setTimeout(() => dismiss(id), ms)
  }, [dismiss])
  const value = useMemo(() => ({ toast }), [toast])
  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-[22rem] max-w-[calc(100vw-2rem)] flex-col gap-2">
        {items.map((i) => {
          const err = i.kind === 'error'
          return (
            <div key={i.id} role={err ? 'alert' : 'status'}
              className="animate-slide-in-right pointer-events-auto relative overflow-hidden rounded-xl border border-slate-200 bg-white shadow-raised">
              <div className="flex items-start gap-3 py-3 pr-9 pl-3.5">
                {err ? <IconWarning className="mt-px h-5 w-5 shrink-0 text-red-500" /> : <IconCheckCircle className="mt-px h-5 w-5 shrink-0 text-emerald-500" />}
                <p className="text-sm text-slate-800">{err ? 'Error: ' : ''}{i.text}</p>
              </div>
              <button onClick={() => dismiss(i.id)} aria-label="Dismiss notification" className="absolute top-2 right-2 rounded-md p-1 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700">
                <IconClose className="h-4 w-4" />
              </button>
              <span aria-hidden="true" className={`absolute bottom-0 left-0 h-0.5 w-full origin-left ${err ? 'bg-red-500' : 'bg-emerald-500'}`}
                style={{ animation: `toast-timer ${i.ms}ms linear forwards` }} />
            </div>
          )
        })}
      </div>
    </ToastCtx.Provider>
  )
}
