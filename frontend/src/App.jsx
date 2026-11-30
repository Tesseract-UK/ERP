import { Suspense, lazy } from 'react'

import { Navigate, Route, Routes } from 'react-router-dom'
import { useAuth } from './AuthContext'
import Layout from './components/Layout'
import { Spinner } from './components/ui'
import Login from './pages/Login'
import AdminLogin from './pages/AdminLogin'
import Signup from './pages/Signup'
import Dashboard from './pages/Dashboard'

// Sign-in screens and the dashboard ship in the main bundle (first paint).
// Every other page downloads when first opened.
//
// After a redeploy, a tab opened earlier asks for chunk files that no longer
// exist. Reload once to pick up the new build instead of showing a blank page;
// the session flag stops a reload loop if the server is genuinely down.
const RELOAD_FLAG = 'hrms-chunk-reload'
const lazyPage = (load) => lazy(() => load().then(
  (module) => {
    try { sessionStorage.removeItem(RELOAD_FLAG) } catch { /* storage blocked */ }
    return module
  },
  (error) => {
    let reloaded = false
    try { reloaded = sessionStorage.getItem(RELOAD_FLAG) === '1' } catch { /* storage blocked */ }
    if (!reloaded) {
      try { sessionStorage.setItem(RELOAD_FLAG, '1') } catch { /* storage blocked */ }
      window.location.reload()
      return new Promise(() => {}) // keep the spinner up until the reload
    }
    throw error
  },
))

const Attendance = lazyPage(() => import('./pages/Attendance'))
const Leaves = lazyPage(() => import('./pages/Leaves'))
const Conversations = lazyPage(() => import('./pages/Conversations'))
const Regularization = lazyPage(() => import('./pages/Regularization'))
const Profile = lazyPage(() => import('./pages/Profile'))
const Approvals = lazyPage(() => import('./pages/Approvals'))
const Requests = lazyPage(() => import('./pages/Requests'))
const Team = lazyPage(() => import('./pages/Team'))
const TeamCalendar = lazyPage(() => import('./pages/TeamCalendar'))
const Employees = lazyPage(() => import('./pages/Employees'))
const EmployeeDetail = lazyPage(() => import('./pages/EmployeeDetail'))
const Policies = lazyPage(() => import('./pages/Policies'))
const Reports = lazyPage(() => import('./pages/Reports'))
const Announcements = lazyPage(() => import('./pages/Announcements'))
const Organization = lazyPage(() => import('./pages/Organization'))
const AuditLogs = lazyPage(() => import('./pages/AuditLogs'))

// Login required; admin always passes role checks unless `noAdmin` is set
// (Admins have no attendance and never raise leave/WFH/regularization).
function Guard({ roles, noAdmin, children }) {
  const { user } = useAuth()

  if (!user) {
    return <Navigate to="/login" replace />
  }

  if (noAdmin && user.role === 'admin') {
    return <Navigate to="/" replace />
  }

  if (
    roles &&
    user.role !== 'admin' &&
    !roles.includes(user.role)
  ) {
    return <Navigate to="/" replace />
  }

  return children
}

export default function App() {
  const { user, loading } = useAuth()

  if (loading) {
    return <Spinner />
  }

  return (
    <Suspense fallback={<Spinner />}>
    <Routes>
      <Route
        path="/login"
        element={user ? <Navigate to="/" replace /> : <Login />}
      />

      <Route
        path="/admin"
        element={user ? <Navigate to="/" replace /> : <AdminLogin />}
      />

      <Route
        path="/signup"
        element={user ? <Navigate to="/" replace /> : <Signup />}
      />

      <Route element={<Guard><Layout /></Guard>}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/attendance" element={<Guard noAdmin><Attendance /></Guard>} />
        <Route path="/leaves" element={<Guard noAdmin><Leaves /></Guard>} />
        <Route path="/wfh" element={<Navigate to="/leaves" replace />} />
        <Route path="/regularization" element={<Guard noAdmin><Regularization /></Guard>} />
        <Route path="/conversations" element={<Conversations />} />
        <Route path="/profile" element={<Profile />} />
        <Route path="/requests" element={<Requests />} />

        <Route
          path="/approvals"
          element={
            <Guard roles={['manager']}>
              <Approvals />
            </Guard>
          }
        />

        <Route
          path="/team"
          element={
            <Guard roles={['manager', 'hr']}>
              <Team />
            </Guard>
          }
        />

        <Route
          path="/team-calendar"
          element={
            <Guard roles={['manager', 'hr']}>
              <TeamCalendar />
            </Guard>
          }
        />

        <Route
          path="/employees"
          element={
            <Guard roles={['hr']}>
              <Employees />
            </Guard>
          }
        />

        <Route
          path="/employees/:id"
          element={
            <Guard roles={['hr']}>
              <EmployeeDetail />
            </Guard>
          }
        />

        <Route
          path="/policies"
          element={
            <Guard roles={['hr']}>
              <Policies />
            </Guard>
          }
        />

        <Route
          path="/reports"
          element={
            <Guard roles={['hr']}>
              <Reports />
            </Guard>
          }
        />

        <Route
          path="/announcements"
          element={
            <Guard roles={['hr']}>
              <Announcements />
            </Guard>
          }
        />

        <Route
          path="/organization"
          element={
            <Guard roles={[]}>
              <Organization />
            </Guard>
          }
        />

        <Route
          path="/audit-logs"
          element={
            <Guard roles={[]}>
              <AuditLogs />
            </Guard>
          }
        />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </Suspense>
  )
}
