import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../lib/authContext'

export default function Login() {
  const { authed, login } = useAuth()
  const nav = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [user, setUser] = useState('')
  const [pw, setPw] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [why] = useState(() => { try { return sessionStorage.getItem('fraud.signout') } catch { return null } })

  if (authed) return <Navigate to={from} replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      await login(user, pw)
      nav(from, { replace: true })
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Sign-in failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-lg font-semibold">Fraud Analytics</h1>
        <p className="text-xs text-slate-500">Analyst sign-in. Demo platform on synthetic data.</p>
        {why && <p className="rounded bg-amber-100 p-2 text-xs text-amber-900">Signed out because the API said: {why}</p>}
        <label className="block text-sm">
          Username
          <input autoFocus autoComplete="username" value={user} onChange={(e) => setUser(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5" />
        </label>
        <label className="block text-sm">
          Password
          <input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)}
            className="mt-1 w-full rounded border border-slate-300 px-2 py-1.5" />
        </label>
        {err && <p role="alert" className="text-sm text-red-700">{err}</p>}
        <button disabled={busy || !user || !pw} className="w-full rounded bg-slate-900 py-2 text-sm font-medium text-white disabled:opacity-50">
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </div>
  )
}
