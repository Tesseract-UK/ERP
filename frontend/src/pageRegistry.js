// Lazily loaded pages, and what each one reads on open.
//
// App.jsx renders these; the sidebar calls prefetchPage() when a link is
// hovered, focused or touched, so by the time the click lands the page code
// is downloaded and its first data is usually already in the read cache.
import { api, getOrgData } from './api'

export const pageLoaders = {
  attendance: () => import('./pages/Attendance'),
  leaves: () => import('./pages/Leaves'),
  conversations: () => import('./pages/Conversations'),
  regularization: () => import('./pages/Regularization'),
  profile: () => import('./pages/Profile'),
  approvals: () => import('./pages/Approvals'),
  requests: () => import('./pages/Requests'),
  team: () => import('./pages/Team'),
  teamCalendar: () => import('./pages/TeamCalendar'),
  employees: () => import('./pages/Employees'),
  employeeDetail: () => import('./pages/EmployeeDetail'),
  policies: () => import('./pages/Policies'),
  reports: () => import('./pages/Reports'),
  announcements: () => import('./pages/Announcements'),
  organization: () => import('./pages/Organization'),
  auditLogs: () => import('./pages/AuditLogs'),
}

const thisMonth = () => {
  const now = new Date()
  return `year=${now.getFullYear()}&month=${now.getMonth() + 1}`
}

// Path → [page loader, reads]. Reads must match the page's own request
// exactly, or the prefetch is wasted (it lands under a different cache key).
const ROUTES = {
  '/': [null, () => ['/dashboard']],
  '/attendance': [pageLoaders.attendance, () => ['/leaves', '/wfh', `/attendance/calendar?${thisMonth()}`]],
  '/leaves': [pageLoaders.leaves, () => ['/leaves', '/wfh', '/leaves/balance']],
  '/regularization': [pageLoaders.regularization, () => ['/regularization']],
  '/conversations': [pageLoaders.conversations, (role) => [`/conversations?scope=${role === 'admin' ? 'all' : 'mine'}`]],
  '/requests': [pageLoaders.requests, () => []],
  '/profile': [pageLoaders.profile, () => []],
  '/approvals': [pageLoaders.approvals, () => ['/approvals/pending']],
  '/team': [pageLoaders.team, () => ['/team/members', '/team/attendance?page=1&page_size=25']],
  '/team-calendar': [pageLoaders.teamCalendar, () => []],
  '/employees': [pageLoaders.employees, () => []],
  '/policies': [pageLoaders.policies, () => ['/hr/policies']],
  '/reports': [pageLoaders.reports, () => []],
  '/announcements': [pageLoaders.announcements, () => ['/admin/announcements']],
  '/organization': [pageLoaders.organization, () => ['/admin/settings']],
  '/audit-logs': [pageLoaders.auditLogs, () => ['/admin/audit-logs?page=1&page_size=50']],
}

const ORG_DATA_PAGES = new Set(['/team', '/employees', '/reports', '/organization'])

export function prefetchPage(path, role) {
  const route = ROUTES[path]
  if (!route) return
  const [loader, reads] = route
  loader?.().catch(() => {}) // a failed preload just means the click loads it
  reads(role).forEach((read) => api.prefetch(read))
  if (ORG_DATA_PAGES.has(path)) getOrgData().catch(() => {})
}

// Download the code (not the data) of every page this user can open, once the
// browser is idle after first paint. Each chunk is a few KB; afterwards no
// menu click ever waits on a download.
export function prefetchPageCode(paths) {
  const run = () => paths.forEach((path) => ROUTES[path]?.[0]?.().catch(() => {}))
  if ('requestIdleCallback' in window) window.requestIdleCallback(run, { timeout: 3000 })
  else window.setTimeout(run, 1500)
}
