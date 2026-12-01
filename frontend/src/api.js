const configuredApiBase = import.meta.env.VITE_API_URL?.trim()
export const API_BASE = (() => {
  const base = configuredApiBase || (import.meta.env.DEV ? 'http://localhost:8000' : '')
  if (!base) return ''
  try {
    const url = new URL(base)
    if (!['http:', 'https:'].includes(url.protocol)) return ''
    if (import.meta.env.PROD && url.protocol !== 'https:') return ''
    return base.replace(/\/+$/, '')
  } catch {
    return ''
  }
})()
const BASE = API_BASE

// Remove bearer tokens saved by earlier builds. Authentication now uses the
// HttpOnly server cookie, which JavaScript cannot read or accidentally expose.
try {
  localStorage.removeItem('hrms_admin_token')
} catch {
  // Storage may be unavailable in restricted browser contexts.
}

let onUnauthorized = () => {}
let refreshInFlight = null

// 401 from these is final: no refresh-and-retry, no global sign-out.
// /auth/me renews from the refresh cookie on the server, so its 401 already
// means "signed out".
const PUBLIC_AUTH_ENDPOINTS = new Set([
  '/auth/me',
  '/auth/login',
  '/auth/admin/login',
  '/auth/signup',
  '/auth/google/login',
  '/auth/google/callback',
  '/auth/refresh',
  '/auth/logout',
])

export const setUnauthorizedHandler = (fn) => {
  onUnauthorized = fn
}

const REFRESH_LOCK = 'tesseract-hrms-refresh'

// Run fn while holding the cross-tab refresh lock (or directly if the browser
// has no Web Locks API). Anything that may rotate the refresh cookie must use
// it: two tabs presenting the same refresh token look like a replay and the
// server revokes the session.
const withRefreshLock = (fn) => (
  globalThis.navigator?.locks?.request
    ? navigator.locks.request(REFRESH_LOCK, fn)
    : fn()
)

async function refreshSession() {
  if (refreshInFlight) return refreshInFlight

  // The refresh cookie is shared by every tab. navigator.locks serialises
  // renewals across tabs, so the tab that waited simply rotates the newest
  // cookie — no extra /auth/me pre-check (that was a wasted 401 per renewal).
  const refreshOnce = async () => {
    const response = await fetch(`${BASE}/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
      cache: 'no-store',
    })
    return response.ok
  }

  refreshInFlight = withRefreshLock(refreshOnce)
    .catch(() => false)
    .finally(() => {
      refreshInFlight = null
    })

  return refreshInFlight
}

// Departments, designations, locations, shifts and managers: read by five
// pages, changed rarely. Shared for a few minutes and dropped on any write,
// so an edit made in this tab is always visible on the next read.
const ORG_DATA_TTL_MS = 5 * 60 * 1000
let orgDataCache = null

export function getOrgData() {
  if (orgDataCache && Date.now() - orgDataCache.at < ORG_DATA_TTL_MS) {
    return orgDataCache.promise
  }
  const entry = { at: Date.now(), promise: null }
  entry.promise = request('/admin/org-data').catch((error) => {
    if (orgDataCache === entry) orgDataCache = null // never cache a failure
    throw error
  })
  orgDataCache = entry
  return entry.promise
}

// ---------- stale-while-revalidate cache for page reads ----------
//
// Opening a page you have seen before paints its last data at once, then
// refreshes it in the background. Memory only (gone on reload or sign-out),
// and emptied by every write, so after you change something no page ever
// shows the pre-change data.
const SWR_FRESH_MS = 10 * 1000 // younger than this: don't even refetch
const SWR_MAX_ENTRIES = 60
const swrCache = new Map() // path -> { at, data }
const swrInFlight = new Map() // path -> promise (dedupes hover-prefetch + mount)
let swrGeneration = 0 // bumped on every write; stale responses are discarded

function clearReadCaches() {
  orgDataCache = null
  swrCache.clear()
  swrInFlight.clear()
  swrGeneration += 1
}

function fetchIntoCache(path) {
  const pending = swrInFlight.get(path)
  if (pending) return pending
  const generation = swrGeneration
  const promise = request(path)
    .then((data) => {
      // A write landed while this read was in flight: its data may predate
      // the write, so hand it to the caller but don't keep it.
      if (generation === swrGeneration) {
        swrCache.delete(path)
        swrCache.set(path, { at: Date.now(), data })
        if (swrCache.size > SWR_MAX_ENTRIES) swrCache.delete(swrCache.keys().next().value)
      }
      return data
    })
    .finally(() => {
      if (swrInFlight.get(path) === promise) swrInFlight.delete(path)
    })
  swrInFlight.set(path, promise)
  return promise
}

// Calls onData with the cached value right away (if any), then with fresh
// data. Resolves to the fresh data; rejects like api.get on failure.
function swr(path, onData) {
  const hit = swrCache.get(path)
  if (hit) {
    onData(hit.data)
    if (Date.now() - hit.at < SWR_FRESH_MS) return Promise.resolve(hit.data)
  }
  return fetchIntoCache(path).then((data) => {
    if (data !== hit?.data) onData(data)
    return data
  })
}

// Warm the cache (e.g. on menu hover) so the page opens with data in hand.
function prefetch(path) {
  const hit = swrCache.get(path)
  if (hit && Date.now() - hit.at < SWR_FRESH_MS) return
  fetchIntoCache(path).catch(() => {})
}

async function request(path, { method = 'GET', body, formData } = {}, hasRetried = false) {
  if (!BASE) {
    throw new Error('HRMS API URL is not configured for this deployment.')
  }

  const isWrite = method !== 'GET'
  if (isWrite) clearReadCaches()

  const headers = {}

  if (body !== undefined && body !== null) {
    headers['Content-Type'] = 'application/json'
  }

  const response = await fetch(`${BASE}${path}`, {
    method,
    headers,
    credentials: 'include',
    body: formData || (
      body !== undefined && body !== null
        ? JSON.stringify(body)
        : undefined
    ),
  })
  // A read that overlapped this write may have cached the old values.
  if (isWrite) clearReadCaches()

  if (response.status === 401) {
    const endpoint = path.split('?')[0]
    const isPublicAuthEndpoint = PUBLIC_AUTH_ENDPOINTS.has(endpoint)

    if (!isPublicAuthEndpoint && !hasRetried) {
      const renewed = await refreshSession()
      if (renewed) {
        return request(path, { method, body, formData }, true)
      }
    }

    if (!isPublicAuthEndpoint) {
      clearReadCaches() // never show one user's cached data to the next
      onUnauthorized()
    }

    let detail = 'Session expired. Please sign in again.'

    try {
      const data = await response.json()

      if (typeof data.detail === 'string') {
        detail = data.detail
      } else if (Array.isArray(data.detail)) {
        detail = data.detail.map((item) => item.msg).join(', ')
      }
    } catch {
      // Keep the default error message if the response is not JSON.
    }

    throw new Error(detail)
  }

  if (!response.ok) {
    let detail = 'Something went wrong'

    try {
      const data = await response.json()

      if (typeof data.detail === 'string') {
        detail = data.detail
      } else if (Array.isArray(data.detail)) {
        detail = data.detail.map((item) => item.msg).join(', ')
      }
    } catch {
      // Keep the default message if the response is not JSON.
    }

    throw new Error(detail)
  }

  if (response.headers.get('content-type')?.includes('text/csv')) {
    return response.blob()
  }

  if (response.status === 204) {
    return null
  }

  return response.json()
}

export const api = {
  get: (path) => request(path),
  swr,
  prefetch,

  // Current user, or null when signed out. One round trip: the server renews
  // an expired access cookie from the refresh cookie itself.
  session: () => withRefreshLock(() => request('/auth/me')).catch(() => null),

  post: (path, body) =>
    request(path, {
      method: 'POST',
      body,
    }),

  put: (path, body) =>
    request(path, {
      method: 'PUT',
      body,
    }),

  del: (path) =>
    request(path, {
      method: 'DELETE',
    }),

  postForm: (path, formData) =>
    request(path, {
      method: 'POST',
      formData,
    }),
}

export async function downloadCsv(path, filename) {
  const blob = await request(path)
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')

  anchor.href = url
  anchor.download = filename
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const localNowIso = () => {
  const date = new Date()

  const pad = (value) => String(value).padStart(2, '0')

  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  )
}
