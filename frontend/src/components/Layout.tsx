import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../lib/authContext'
import { useTheme } from '../lib/themeContext'
import MockBanner from './MockBanner'

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded px-3 py-1.5 text-sm font-medium ${isActive ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-200'}`

export default function Layout() {
  const { logout } = useAuth()
  const { theme, toggle } = useTheme()
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-4 px-4 py-2">
          <span className="font-semibold">Fraud Analytics</span>
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800">synthetic data</span>
          <nav className="ml-4 flex flex-wrap gap-1">
            <NavLink to="/" end className={link}>Overview</NavLink>
            <NavLink to="/claims" className={link}>Claims</NavLink>
            <NavLink to="/upload" className={link}>Upload</NavLink>
            <NavLink to="/live" className={link}>Live claims</NavLink>
            <NavLink to="/runs" className={link}>Agent runs</NavLink>
            <NavLink to="/alerts" className={link}>Alerts</NavLink>
            <NavLink to="/audit" className={link}>Audit</NavLink>
            <NavLink to="/model" className={link}>Model monitor</NavLink>
          </nav>
          <button onClick={toggle} aria-pressed={theme === 'dark'} title="Switch between light and dark theme"
            className="ml-auto rounded border border-slate-300 px-2 py-1 text-xs text-slate-700 hover:bg-slate-100">
            {theme === 'dark' ? '☀ Light' : '☾ Dark'}
          </button>
          <button onClick={logout} className="text-sm text-slate-600 hover:underline">Sign out</button>
        </div>
      </header>
      <MockBanner />
      <main className="mx-auto max-w-7xl px-4 py-5">
        <Outlet />
      </main>
    </div>
  )
}
