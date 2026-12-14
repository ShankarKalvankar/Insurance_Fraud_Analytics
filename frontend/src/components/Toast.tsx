import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { ToastCtx, type ToastKind } from './toastContext'

interface Item { id: number; kind: ToastKind; text: string }

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([])
  const toast = useCallback((kind: ToastKind, text: string) => {
    const id = Date.now() + Math.random()
    setItems((p) => [...p, { id, kind, text }])
    setTimeout(() => setItems((p) => p.filter((i) => i.id !== id)), kind === 'error' ? 8000 : 4000)
  }, [])
  const value = useMemo(() => ({ toast }), [toast])
  return (
    <ToastCtx.Provider value={value}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
        {items.map((i) => (
          <div key={i.id} role={i.kind === 'error' ? 'alert' : 'status'}
            className={`rounded-md border px-3 py-2 text-sm shadow ${i.kind === 'error' ? 'border-red-200 bg-red-50 text-red-900' : 'border-emerald-200 bg-emerald-50 text-emerald-900'}`}>
            {i.kind === 'error' ? 'Error: ' : ''}{i.text}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}
