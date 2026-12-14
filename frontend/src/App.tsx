import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import Layout from './components/Layout'
import { useAuth } from './lib/authContext'
import ClaimDetail from './pages/ClaimDetail'
import Claims from './pages/Claims'
import Login from './pages/Login'
import Overview from './pages/Overview'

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
        <Route path="*" element={<p className="p-8 text-slate-500">Page not found.</p>} />
      </Route>
    </Routes>
  )
}
