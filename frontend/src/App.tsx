import { useEffect } from 'react'
import { Navigate, useNavigate, Route, Routes, useLocation } from 'react-router-dom'
import Layout from './components/Layout'
import { useAuth } from './lib/authContext'
import Alerts from './pages/Alerts'
import Audit from './pages/Audit'
import ClaimDetail from './pages/ClaimDetail'
import Claims from './pages/Claims'
import Live from './pages/Live'
import Login from './pages/Login'
import ModelMonitor from './pages/ModelMonitor'
import Overview from './pages/Overview'
import RunDetailPage from './pages/RunDetailPage'
import Runs from './pages/Runs'
import Upload from './pages/Upload'

function Protected({ children }: { children: React.ReactNode }) {
  const { authed } = useAuth()
  const loc = useLocation()
  if (!authed) return <Navigate to="/login" replace state={{ from: loc.pathname + loc.search }} />
  return <>{children}</>
}

// A page refresh always lands on the Overview (the login stays saved), instead of the login page or a deep link.
const FIRST_LOAD_PATH = typeof window !== 'undefined' ? window.location.pathname : '/'
const isReload = typeof performance !== 'undefined' && performance.getEntriesByType?.('navigation').some((n) => (n as PerformanceNavigationTiming).type === 'reload')

export default function App() {
  const nav = useNavigate()
  useEffect(() => {
    if (isReload && FIRST_LOAD_PATH !== '/' && FIRST_LOAD_PATH !== '/login') nav('/', { replace: true })
  }, [nav])
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Protected><Layout /></Protected>}>
        <Route index element={<Overview />} />
        <Route path="claims" element={<Claims />} />
        <Route path="claims/:claimId" element={<ClaimDetail />} />
        <Route path="live" element={<Live />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:runId" element={<RunDetailPage />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="audit" element={<Audit />} />
        <Route path="upload" element={<Upload />} />
        <Route path="model" element={<ModelMonitor />} />
        <Route path="*" element={<div className="py-16 text-center"><p className="text-5xl font-semibold tracking-tight text-slate-300">404</p><p className="mt-2 text-slate-500">Page not found.</p></div>} />
      </Route>
    </Routes>
  )
}
