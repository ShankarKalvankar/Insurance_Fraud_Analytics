import { createContext, useContext } from 'react'

export interface AuthState {
  authed: boolean
  login: (username: string, password: string) => Promise<void>
  logout: () => void
}

export const AuthCtx = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const v = useContext(AuthCtx)
  if (!v) throw new Error('useAuth outside AuthProvider')
  return v
}
