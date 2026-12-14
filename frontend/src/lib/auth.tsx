import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AuthCtx } from './authContext'
import { api, getToken, setToken, setUnauthorizedHandler } from './api'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [authed, setAuthed] = useState(() => !!getToken())
  const qc = useQueryClient()

  const logout = useCallback(() => {
    setToken(null)
    setAuthed(false)
    qc.clear()
  }, [qc])

  useEffect(() => setUnauthorizedHandler(logout), [logout])

  const login = useCallback(async (username: string, password: string) => {
    const r = await api<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
    setToken(r.access_token)
    setAuthed(true)
  }, [])

  const value = useMemo(() => ({ authed, login, logout }), [authed, login, logout])
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}
