const apiBase = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export function apiUrl(path) {
  return `${apiBase}/api/${path}`
}

export async function request(path, options) {
  const response = await fetch(apiUrl(path), options)
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(data?.error ?? (typeof data?.detail === 'string' ? data.detail : `Request failed (${response.status}).`))
  }
  if (data === null && path !== 'plan' && !path.startsWith('plan/')) throw new Error('The backend returned an invalid or empty response.')
  return data
}

export async function readHealth(signal) {
  const health = await request('health', { signal })
  if (health.status !== 'ok' || health.database !== 'ok') {
    throw new Error('Backend health check failed')
  }
  return health
}

export function uploadFile(file) {
  const body = new FormData()
  body.append('file', file)
  return request('ingest', { method: 'POST', body, signal: AbortSignal.timeout(135000) })
}
