import { CheckCircle2, CircleAlert, LoaderCircle } from 'lucide-react'

export function ConnectionStatus({ health, loading }) {
  const backend = loading ? 'Checking connection' : health ? 'Connected' : 'Unavailable'
  const provider = loading ? 'Checking configuration' : health?.model_configured ? 'Configured' : health ? 'Configuration missing' : 'Unknown'
  const Icon = loading ? LoaderCircle : health ? CheckCircle2 : CircleAlert
  const color = loading ? 'text-slate-500' : health ? 'text-emerald-700' : 'text-red-700'

  return (
    <dl className="divide-y divide-[#E5E9F3] text-sm" aria-live="polite">
      <div className="flex flex-wrap items-center justify-between gap-2 py-4">
        <dt className="font-semibold text-slate-900">Backend and database</dt>
        <dd className={`flex items-center gap-2 ${color}`}>
          <Icon size={16} aria-hidden="true" />{backend}
        </dd>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 py-4">
        <dt className="font-semibold text-slate-900">Model provider</dt>
        <dd className={health && !health.model_configured ? 'text-amber-700' : 'text-slate-600'}>{provider}</dd>
      </div>
    </dl>
  )
}
