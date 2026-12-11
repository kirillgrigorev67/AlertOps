import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuth } from './components/AuthContext'
import Layout from './components/Layout'
import Dashboards from './pages/Dashboards'
import ActiveAlerts from './pages/ActiveAlerts'
import AlertDetail from './pages/AlertDetail'
import AlertRules from './pages/AlertRules'
import AlertHistory from './pages/AlertHistory'
import CreateAlert from './pages/CreateAlert'
import Providers from './pages/Providers'
import NotificationChannels from './pages/NotificationChannels'
import Users from './pages/Users'
import Login from './pages/Login'
import StatusPage from './pages/StatusPage'
import FeedbackStats from './pages/FeedbackStats'
import RuleHealth from './pages/RuleHealth'

function App() {
  const { isAuthenticated, isAdmin } = useAuth()

  // Public status page — no auth, no layout
  const statusPageEnabled = window.location.pathname === '/status'

  if (statusPageEnabled) {
    return <StatusPage />
  }

  if (!isAuthenticated) {
    return <Login />
  }

  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Dashboards />} />
        <Route path="/dashboards" element={<Dashboards />} />
        <Route path="/create-alert" element={<CreateAlert />} />
        <Route path="/alerts" element={<ActiveAlerts />} />
        <Route path="/alerts/:id" element={<AlertDetail />} />
        <Route path="/rules" element={<AlertRules />} />
        <Route path="/history" element={<AlertHistory />} />
        <Route path="/providers" element={isAdmin ? <Providers /> : <Navigate to="/" replace />} />
        <Route path="/channels" element={isAdmin ? <NotificationChannels /> : <Navigate to="/" replace />} />
        <Route path="/users" element={isAdmin ? <Users /> : <Navigate to="/" replace />} />
        <Route path="/feedback" element={isAdmin ? <FeedbackStats /> : <Navigate to="/" replace />} />
        <Route path="/rules/health" element={isAdmin ? <RuleHealth /> : <Navigate to="/" replace />} />
      </Routes>
    </Layout>
  )
}

export default App
