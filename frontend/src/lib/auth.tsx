import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AuthCtx } from './authContext'
import { api, getToken, setToken, setUnauthorizedHandler } from './api'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [authed, setAuthed] = useState(() => !!getToken())
  const [ready, setReady] = useState(() => !!getToken())
  const qc = useQueryClient()

  // No saved token? The sign-in cookie may still be valid (e.g. the browser dropped local storage): ask the API.
  useEffect(() => {
    if (ready) return
    fetch('/api/me', { credentials: 'same-origin' })
      .then((r) => setAuthed(r.ok))
      .catch(() => setAuthed(false))
      .finally(() => setReady(true))
  }, [ready])

  const logout = useCallback(() => {
    fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' }).catch(() => {})
    setToken(null)
    setAuthed(false)
    qc.clear()
  }, [qc])

  useEffect(() => {
    setUnauthorizedHandler(logout) // no return value: React would run it as the effect's cleanup, i.e. log you out on every load
  }, [logout])

  // another tab signed in or out: follow it instead of keeping a stale state
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === 'fraud.token' || e.key === null) setAuthed(!!getToken())
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const login = useCallback(async (username: string, password: string) => {
    const r = await api<{ access_token: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    })
    setToken(r.access_token)
    setAuthed(true)
  }, [])

  const value = useMemo(() => ({ authed, login, logout }), [authed, login, logout])
  if (!ready) return null
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}
