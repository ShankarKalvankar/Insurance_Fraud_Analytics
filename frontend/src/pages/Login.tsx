import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { IconChart, IconEye, IconEyeOff, IconFlow, IconLock, IconShield, IconUser, IconWarning, Logo } from '../components/icons'
import { useAuth } from '../lib/authContext'

const POINTS = [
  { icon: IconChart, title: 'Every claim scored', text: 'Rules and an XGBoost model rank claims, and every score says why.' },
  { icon: IconFlow, title: 'Cases prepared for you', text: 'The investigation agent gathers the facts, checks documents and drafts the report.' },
  { icon: IconShield, title: 'People decide, everything is logged', text: 'High-risk, hold and refer outcomes wait for a person; every action is in the audit log.' },
]

export default function Login() {
  const { authed, login } = useAuth()
  const nav = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [user, setUser] = useState('')
  const [pw, setPw] = useState('')
  const [show, setShow] = useState(false)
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
    // The whole page sits on the dark abstract background (the same in both themes); the form is a card on top of it.
    <div className="relative isolate grid min-h-screen overflow-hidden bg-shell lg:grid-cols-[1.1fr_1fr]">
      <div aria-hidden="true" className="hero-bg animate-ken-burns absolute inset-0 -z-10" />
      <div aria-hidden="true" className="absolute inset-0 -z-10 bg-[radial-gradient(ellipse_at_75%_50%,rgb(6_11_23/0)_0%,rgb(6_11_23/0.45)_70%)]" />
      <div aria-hidden="true" className="animate-drift absolute -top-40 -left-32 -z-10 h-[30rem] w-[30rem] rounded-full bg-brand-600/25 blur-3xl" />

      <aside className="relative hidden flex-col justify-between p-10 lg:flex xl:p-14">
        <div className="relative flex items-center gap-3">
          <Logo className="h-10 w-10" />
          <div className="leading-tight">
            <div className="text-base font-semibold text-shell-strong">Fraud Analytics</div>
            <div className="text-xs text-shell-muted">Claims risk console</div>
          </div>
        </div>

        <div className="relative max-w-md">
          <h2 className="hero-text animate-fade-up text-3xl leading-tight font-semibold tracking-tight text-shell-strong xl:text-4xl">
            Find the claims that need a closer look.
          </h2>
          <p className="hero-text animate-fade-up mt-4 text-sm leading-relaxed text-hero-muted [animation-delay:80ms]">
            Every health claim gets a risk score with its reasons. The riskiest go to a person first, and the agent can gather the evidence for them.
          </p>
          <ul className="stagger mt-10 space-y-5">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-4">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-[rgb(255_255_255/0.07)] text-brand-400 ring-1 ring-[rgb(255_255_255/0.12)] backdrop-blur-sm"><p.icon /></span>
                <div>
                  <div className="hero-text text-sm font-semibold text-shell-strong">{p.title}</div>
                  <div className="hero-text mt-0.5 text-[13px] leading-relaxed text-hero-muted">{p.text}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>

        <p className="hero-text relative text-xs text-hero-muted">Demo platform on synthetic data. Scores rank claims for review; they are not findings of fraud.</p>
      </aside>

      <main className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="animate-fade-up w-full max-w-sm rounded-2xl bg-white p-7 shadow-[0_30px_60px_-20px_rgb(0_0_0/0.55)] ring-1 ring-[rgb(255_255_255/0.08)] sm:p-8">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <Logo className="h-10 w-10" />
            <span className="text-base font-semibold">Fraud Analytics</span>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Welcome back</h1>
          <p className="mt-1 text-sm text-slate-500">Analyst sign-in. Demo platform on synthetic data.</p>

          {why && (
            <p className="mt-5 flex gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <IconWarning className="h-4 w-4 shrink-0" />Signed out because the API said: {why}
            </p>
          )}

          <div className="mt-6 space-y-4">
            <div>
              <label htmlFor="login-user" className="label">Username</label>
              <div className="relative mt-1.5">
                <IconUser className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input id="login-user" autoFocus autoComplete="username" value={user} onChange={(e) => setUser(e.target.value)}
                  className="field w-full py-2 pl-9" />
              </div>
            </div>
            <div>
              <label htmlFor="login-pw" className="label">Password</label>
              <div className="relative mt-1.5">
                <IconLock className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input id="login-pw" type={show ? 'text' : 'password'} autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)}
                  className="field w-full py-2 pr-10 pl-9" />
                <button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'} aria-pressed={show}
                  className="absolute top-1/2 right-1.5 -translate-y-1/2 rounded-md p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700">
                  {show ? <IconEyeOff className="h-4 w-4" /> : <IconEye className="h-4 w-4" />}
                </button>
              </div>
            </div>
          </div>

          {err && (
            <p role="alert" className="animate-slide-down mt-4 flex gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
              <IconWarning className="mt-px h-4 w-4 shrink-0" />{err}
            </p>
          )}

          <button disabled={busy || !user || !pw} className="btn btn-primary mt-6 w-full py-2.5">
            {busy && <span aria-hidden="true" className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />}
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </main>
    </div>
  )
}
