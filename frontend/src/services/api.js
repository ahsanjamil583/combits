const apiBase = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export async function readHealth(signal) {
  const response = await fetch(`${apiBase}/api/health`, { signal })
  if (!response.ok) throw new Error(`Health endpoint returned ${response.status}`)
  const health = await response.json()
  if (health.status !== 'ok' || health.database !== 'ok') {
    throw new Error('Backend health check failed')
  }
  return health
}
