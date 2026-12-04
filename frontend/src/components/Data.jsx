import { AlertCircle, CheckCircle2, CircleHelp, FileText, LoaderCircle } from 'lucide-react'

const formatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 })

export function valueText(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'number') return formatter.format(value)
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value) && value.every(item => typeof item !== 'object')) return value.join(', ') || '—'
  if (typeof value === 'object') return JSON.stringify(value, null, 2)
  return String(value)
}

const labels = {
  required_kg: 'Required (kg)', delivered_kg: 'Scheduled (kg)', unmet_kg: 'Unmet (kg)',
  cargo_kg: 'Cargo (kg)', capacity_kg: 'Capacity (kg)', source_ids: 'Sources',
  inputs: 'Input tokens', outputs: 'Output tokens', total: 'Total tokens',
  estimated_required_cost: 'Estimated cost', remaining_stock_kg: 'Stock remaining (kg)',
  worker: 'Worker', id: 'ID', procurement_cost: 'Procurement cost',
}

export function labelFor(key) {
  return labels[key] || key.replaceAll('_', ' ').replace(/^\w/, value => value.toUpperCase())
}

export function Status({ value }) {
  const status = value || 'Unavailable'
  const type = /rejected|failed|violation|error|timeout|malformed/.test(status) ? 'danger'
    : /stale|unresolved|held|shortage|conflict|review|partial/.test(status) ? 'warning'
      : /passed|accepted|success|validated|completed|updated|connected|planned|scheduled/.test(status) ? 'success' : 'neutral'
  const Icon = type === 'success' ? CheckCircle2 : type === 'danger' || type === 'warning' ? AlertCircle : CircleHelp
  return <span className={`status status-${type}`}><Icon size={13} aria-hidden="true" />{labelFor(status)}</span>
}

export function Panel({ title, action, children, className = '' }) {
  return <section className={`panel ${className}`}>
    {title && <div className="panel-heading"><h2>{title}</h2>{action}</div>}
    {children}
  </section>
}

export function Empty({ title, children }) {
  return <div className="empty"><FileText size={23} aria-hidden="true" /><strong>{title}</strong>{children && <p>{children}</p>}</div>
}

export function RequestState({ loading, error, onRetry, children }) {
  if (loading) return <div className="request-state" role="status"><LoaderCircle className="spin" size={19} /> Loading information</div>
  if (error) return <div className="request-state error" role="alert"><AlertCircle size={20} /> <span>{error}</span><button type="button" className="secondary" onClick={onRetry}>Retry</button></div>
  return children
}

export function Metrics({ values }) {
  return <div className="metrics">
    {values.map(({ key, label, value, sub, icon: Icon, color }) => <div className="metric panel" key={key || label}>
      {Icon && <span className={`metric-icon ${color || ''}`}><Icon size={19} aria-hidden="true" /></span>}
      <div className="metric-label">{label}</div>
      <strong>{valueText(value)}</strong>
      {sub && <small>{sub}</small>}
    </div>)}
  </div>
}

function Fields({ value }) {
  if (!value || typeof value !== 'object') return valueText(value)
  if (Array.isArray(value) && value.every(item => typeof item !== 'object')) return valueText(value)
  return <details className="inline-record"><summary>{Array.isArray(value) ? `${value.length} records` : 'View details'}</summary><pre>{valueText(value)}</pre></details>
}

export function DataTable({ rows, columns, empty = 'No records available' }) {
  if (!rows?.length) return <Empty title={empty} />
  const visible = columns || [...new Set(rows.flatMap(row => Object.keys(row)))].filter(key => key !== 'rule')
  return <div className="table-wrap" tabIndex="0" aria-label="Scrollable data table"><table>
    <thead><tr>{visible.map(column => <th scope="col" key={column}>{labelFor(column)}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={row.id || `${row.camp || row.worker || row.fund || ''}-${index}`}>
      {visible.map(column => <td key={column}>{column === 'status' ? <Status value={row[column]} /> : <Fields value={row[column]} />}</td>)}
    </tr>)}</tbody>
  </table></div>
}

export function Code({ value }) {
  return <pre className="code">{valueText(value)}</pre>
}
