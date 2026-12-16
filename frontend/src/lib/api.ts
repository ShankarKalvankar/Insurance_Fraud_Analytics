const TOKEN_KEY = 'fraud.token'

const stores = (): Storage[] => {
  const out: Storage[] = []
  for (const k of ['localStorage', 'sessionStorage'] as const) {
    try { out.push(window[k]) } catch { /* storage blocked in this browser */ }
  }
  return out
}
export const getToken = (): string | null => {
  for (const st of stores()) {
    try { const t = st.getItem(TOKEN_KEY); if (t) return t } catch { /* ignore */ }
  }
  return null
}
export const setToken = (t: string | null) => {
  for (const st of stores()) {
    try { if (t) st.setItem(TOKEN_KEY, t); else st.removeItem(TOKEN_KEY) } catch { /* ignore */ }
  }
}

export class ApiError extends Error {
  status: number
  body?: unknown
  constructor(status: number, message: string, body?: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}

/** Called when the API says the token is missing/expired, so the app can go back to the login page. */
let onUnauthorized: () => void = () => {}
export const setUnauthorizedHandler = (fn: () => void) => (onUnauthorized = fn)

export const authHeaders = (): Record<string, string> => {
  const t = getToken()
  return t ? { Authorization: `Bearer ${t}` } : {}
}

/** Token missing/expired: clear it and send the user back to the login page. */
export function handleUnauthorized(sentToken?: string | null) {
  // A stale request (e.g. from another tab still holding an old token) must not sign out a newer, valid login.
  if (sentToken !== undefined && getToken() !== sentToken) return
  setToken(null)
  onUnauthorized()
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  // a FormData body needs the browser's own multipart Content-Type (with the boundary), so only JSON gets a header here
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  let res: Response
  try {
    res = await fetch(`/api${path}`, { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the API. Is the backend running on port 8000?')
  }
  if (res.status === 401 && path !== '/auth/login') {
    let why = ''
    try { why = String((await res.clone().json()).detail ?? '') } catch { /* not JSON */ }
    try { sessionStorage.setItem('fraud.signout', `${path}: ${why || 'unauthorized'} (token sent: ${token ? 'yes' : 'no'})`) } catch { /* ignore */ }
    handleUnauthorized(token)
  }
  if (!res.ok) {
    let msg = res.statusText
    let parsed: unknown
    try {
      const body = await res.json()
      parsed = body
      msg = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
    } catch { /* not JSON */ }
    throw new ApiError(res.status, msg, parsed)
  }
  return res
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json() as Promise<T>
}

/** Document files need the Bearer token, so an <img>/<iframe> can't load them directly: fetch -> blob URL. */
export async function fetchBlobUrl(path: string): Promise<string> {
  const res = await request(path.replace(/^\/api/, ''))
  return URL.createObjectURL(await res.blob())
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') u.set(k, String(v))
  const s = u.toString()
  return s ? `?${s}` : ''
}

/** Download a file the API serves behind the login (template, sample, results): fetch with the token, then save the blob. */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const url = await fetchBlobUrl(path)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}
