import { createContext, useContext } from 'react'

export type ToastKind = 'ok' | 'error'
export const ToastCtx = createContext<{ toast: (kind: ToastKind, text: string) => void }>({ toast: () => {} })
export const useToast = () => useContext(ToastCtx).toast
