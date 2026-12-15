import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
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

export default function App() {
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
        <Route path="*" element={<p className="p-8 text-slate-500">Page not found.</p>} />
      </Route>
    </Routes>
  )
}
