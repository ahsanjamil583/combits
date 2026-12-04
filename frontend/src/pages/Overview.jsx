import { Activity, RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { ConnectionStatus } from '../components/ConnectionStatus.jsx'
import { readHealth } from '../services/api.js'

export function Overview() {
  const [health, setHealth] = useState(null)
  const [loading, setLoading] = useState(true)
  const [check, setCheck] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const timeout = setTimeout(() => {
      controller.abort()
      setHealth(null)
      setLoading(false)
    }, 5000)
    readHealth(controller.signal)
      .then(status => {
        if (!controller.signal.aborted) setHealth(status)
      })
      .catch(() => {
        if (!controller.signal.aborted) setHealth(null)
      })
      .finally(() => {
        clearTimeout(timeout)
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => {
      clearTimeout(timeout)
      controller.abort()
    }
  }, [check])

  return (
    <>
      <header className="bg-linear-to-r from-[#102A43] to-[#081827] px-6 py-5 text-white">
        <div className="mx-auto flex max-w-4xl items-center gap-3 font-bold">
          <Activity size={21} aria-hidden="true" /> ReliefOps AI
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-6 py-10 sm:py-16">
        <h1 className="mb-6 text-3xl font-extrabold tracking-tight text-slate-900">System status</h1>
        <section aria-label="Connection status" className="rounded-2xl border border-[#E5E9F3] bg-white px-6 pt-2 pb-5 shadow-sm">
          <ConnectionStatus health={health} loading={loading} />
          <button
            className="mt-2 inline-flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50"
            disabled={loading}
            onClick={() => {
              setLoading(true)
              setCheck(value => value + 1)
            }}
            type="button"
          >
            <RefreshCw size={15} aria-hidden="true" /> Refresh status
          </button>
        </section>
      </main>
    </>
  )
}
