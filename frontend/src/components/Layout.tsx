import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../lib/authContext'

const link = ({ isActive }: { isActive: boolean }) =>
  `rounded px-3 py-1.5 text-sm font-medium ${isActive ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-200'}`

export default function Layout() {
  const { logout } = useAuth()
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-4 px-4 py-2">
          <span className="font-semibold">Fraud Analytics</span>
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800">synthetic data</span>
          <nav className="ml-4 flex gap-1">
            <NavLink to="/" end className={link}>Overview</NavLink>
            <NavLink to="/claims" className={link}>Claims</NavLink>
          </nav>
          <button onClick={logout} className="ml-auto text-sm text-slate-600 hover:underline">Sign out</button>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-5">
        <Outlet />
      </main>
    </div>
  )
}
