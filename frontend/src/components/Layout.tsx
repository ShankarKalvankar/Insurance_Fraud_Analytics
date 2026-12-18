import { useEffect, useState, type ComponentType } from 'react'
import { useQuery } from '@tanstack/react-query'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { api } from '../lib/api'
import { useAuth } from '../lib/authContext'
import { useTheme } from '../lib/themeContext'
import { IconBell, IconChart, IconClaims, IconClose, IconFlow, IconGrid, IconLogout, IconMenu, IconMoon, IconPulse, IconShield, IconSun, IconUpload, Logo } from './icons'

type Item = { to: string; label: string; icon: ComponentType<{ className?: string }>; end?: boolean }
const NAV: { group: string; items: Item[] }[] = [
  { group: 'Monitor', items: [
    { to: '/', label: 'Overview', icon: IconGrid, end: true },
    { to: '/claims', label: 'Claims', icon: IconClaims },
    { to: '/live', label: 'Live claims', icon: IconPulse },
    { to: '/alerts', label: 'Alerts', icon: IconBell },
  ] },
  { group: 'Investigate', items: [
    { to: '/upload', label: 'Upload', icon: IconUpload },
    { to: '/runs', label: 'Agent runs', icon: IconFlow },
  ] },
  { group: 'Governance', items: [
    { to: '/model', label: 'Model monitor', icon: IconChart },
    { to: '/audit', label: 'Audit', icon: IconShield },
  ] },
]

function where(path: string): { group: string; label: string } | null {
  for (const g of NAV) {
    for (const i of g.items) {
      if (i.end ? path === i.to : path === i.to || path.startsWith(`${i.to}/`)) return { group: g.group, label: i.label }
    }
  }
  return null
}

/** Which LLM the backend runs. Mock is shown in amber so nobody mistakes template text for a real model's. */
function ProviderChip() {
  const h = useQuery({
    queryKey: ['health'],
    queryFn: async () => (await fetch('/api/health')).json() as Promise<{ llm_provider?: string }>,
    staleTime: 60_000,
  })
  const p = h.data?.llm_provider
  if (!p) return null
  const mock = p === 'mock'
  return (
    <span title={mock ? 'The agent text is generated from templates, not by a real model. Set LLM_PROVIDER in .env to use one.' : `The agent writes with the ${p} provider`}
      className={`hidden items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset sm:inline-flex ${mock ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-emerald-50 text-emerald-700 ring-emerald-200'}`}>
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${mock ? 'bg-amber-500' : 'bg-emerald-500'}`} />
      {mock ? 'Mock LLM' : `LLM: ${p}`}
    </span>
  )
}

export default function Layout() {
  const { logout } = useAuth()
  const { theme, toggle } = useTheme()
  const { pathname } = useLocation()
  const [open, setOpen] = useState(false) // the sidebar as a drawer on small screens
  const me = useQuery({ queryKey: ['me'], queryFn: () => api<{ username: string }>('/me'), staleTime: Infinity, retry: false })
  const user = me.data?.username
  const here = where(pathname)

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  return (
    <div className="min-h-screen">
      {open && <div aria-hidden="true" onClick={() => setOpen(false)} className="animate-fade-in fixed inset-0 z-30 bg-black/40 backdrop-blur-[2px] lg:hidden" />}

      <aside className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-shell-line bg-shell transition-transform duration-300 ease-[var(--ease-out-expo)] lg:translate-x-0 ${open ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex h-16 items-center gap-3 px-5">
          <Logo className="h-9 w-9" />
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[15px] font-semibold text-shell-strong">Fraud Analytics</div>
            <div className="truncate text-[11px] text-shell-muted">Claims risk console</div>
          </div>
          <button onClick={() => setOpen(false)} aria-label="Close menu" className="ml-auto rounded-md p-1 text-shell-text hover:bg-shell-raised hover:text-shell-strong lg:hidden">
            <IconClose />
          </button>
        </div>
        <nav aria-label="Main" className="flex-1 space-y-6 overflow-y-auto px-3 py-4">
          {NAV.map((g) => (
            <div key={g.group}>
              <div className="px-3 pb-2 text-[10px] font-semibold tracking-[0.14em] text-shell-muted uppercase">{g.group}</div>
              <div className="space-y-0.5">
                {g.items.map((i) => (
                  <NavLink key={i.to} to={i.to} end={i.end} onClick={() => setOpen(false)}
                    className={({ isActive }) => `group relative flex items-center gap-3 rounded-lg px-3 py-2 text-[13px] font-medium transition-colors duration-150 ${isActive ? 'bg-shell-active text-shell-strong' : 'text-shell-text hover:bg-shell-raised hover:text-shell-strong'}`}>
                    {({ isActive }) => (
                      <>
                        {isActive && <span aria-hidden="true" className="animate-scale-in absolute inset-y-2 left-0 w-[3px] rounded-r-full bg-brand-400" />}
                        <i.icon className={`h-[18px] w-[18px] shrink-0 transition-colors ${isActive ? 'text-brand-400' : 'text-shell-muted group-hover:text-shell-text'}`} />
                        {i.label}
                        {i.to === '/live' && <span aria-hidden="true" className="live-dot ml-auto" />}
                      </>
                    )}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="m-3 rounded-lg border border-shell-line bg-shell-raised p-3 text-[11px] leading-relaxed text-shell-muted">
          <div className="font-medium text-shell-text">Synthetic data</div>
          Scores rank claims for review. A person makes every decision.
        </div>
      </aside>

      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/80 backdrop-blur-md">
          <div className="flex h-16 items-center gap-3 px-4 sm:px-6">
            <button onClick={() => setOpen(true)} aria-label="Open menu" className="btn btn-icon lg:hidden"><IconMenu /></button>
            {here && (
              <nav aria-label="Breadcrumb" className="hidden min-w-0 items-center gap-1.5 text-sm sm:flex">
                <span className="text-slate-500">{here.group}</span>
                <span aria-hidden="true" className="text-slate-300">/</span>
                <span className="truncate font-medium text-slate-800">{here.label}</span>
              </nav>
            )}
            <div className="ml-auto flex items-center gap-2">
              <ProviderChip />
              <button onClick={toggle} aria-pressed={theme === 'dark'} aria-label={theme === 'dark' ? 'Light theme' : 'Dark theme'}
                title="Switch between light and dark theme" className="btn btn-icon">
                {theme === 'dark' ? <IconSun className="h-[18px] w-[18px] animate-scale-in" /> : <IconMoon className="h-[18px] w-[18px] animate-scale-in" />}
              </button>
              <div className="mx-1 hidden h-6 w-px bg-slate-200 sm:block" aria-hidden="true" />
              {user && (
                <span className="hidden items-center gap-2 sm:inline-flex">
                  <span aria-hidden="true" className="grid h-8 w-8 place-items-center rounded-full bg-gradient-to-br from-brand-500 to-indigo-600 text-xs font-semibold text-on-brand uppercase">{user.slice(0, 2)}</span>
                  <span className="text-sm font-medium text-slate-700">{user}</span>
                </span>
              )}
              <button onClick={logout} className="btn btn-ghost px-2.5"><IconLogout className="h-[18px] w-[18px]" />Sign out</button>
            </div>
          </div>
        </header>
        <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8">
          <div key={pathname} className="animate-page-in">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
