import { useState } from 'react'
import { AlertCircle, CheckCircle2, CircleHelp, FileText, LoaderCircle, ChevronLeft, ChevronRight, Search, Copy, Check } from 'lucide-react'

const formatter = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 3 })
export const money = value => value == null ? null : `Rs ${formatter.format(value)}`
export function valueText(value) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'number') return formatter.format(value)
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (Array.isArray(value) && value.every(item => item !== null && typeof item !== 'object')) return value.join(', ') || '—'
  if (typeof value === 'object') return JSON.stringify(value, null, 2)
  return String(value)
}
const labels = { required_kg: 'Required (kg)', delivered_kg: 'Scheduled (kg)', unmet_kg: 'Unmet (kg)', cargo_kg: 'Cargo (kg)', capacity_kg: 'Capacity (kg)', source_ids: 'Sources', source_id: 'Source', input_tokens: 'Input tokens', output_tokens: 'Output tokens', total_tokens: 'Total tokens', estimated_required_cost: 'Estimated cost', remaining_stock_kg: 'Stock remaining (kg)', worker: 'Worker', id: 'ID', procurement_cost: 'Procurement cost', kg:'Weight (kg)', available_capacity:'Free spaces', held:'On hold', valid:'Valid', shortages:'Resource gaps', review_required:'Review required', planning_id:'Planning ID', vehicle_id:'Vehicle ID' }
export function labelFor(key) { return labels[key] || String(key ?? '').replaceAll('_', ' ').replace(/^\w/, value => value.toUpperCase()) }
export function Status({ value }) {
  const status = String(value || 'Unavailable')
  const type = /rejected|failed|violation|error|timeout|malformed/.test(status) ? 'danger'
    : /stale|unresolved|held|shortage|conflict|review|partial|mixed/.test(status) ? 'warning'
      : /^(valid|passed|accepted|success|validated|completed|updated|connected|planned|scheduled|processed|ok)$/.test(status) ? 'success' : 'neutral'
  const Icon = type === 'success' ? CheckCircle2 : type === 'danger' || type === 'warning' ? AlertCircle : CircleHelp
  return <span className={`status status-${type}`}><Icon size={13} aria-hidden="true" />{labelFor(status)}</span>
}
export function Panel({ title, action, subtitle, children, className = '' }) {
  return <section className={`panel ${className}`}>
    {(title || action) && <div className="panel-heading"><div>{title && <h2>{title}</h2>}{subtitle && <p>{subtitle}</p>}</div>{action}</div>}{children}
  </section>
}
export function Empty({ title, children }) { return <div className="empty"><span className="empty-icon"><FileText size={23} aria-hidden="true" /></span><strong>{title}</strong>{children && <div>{children}</div>}</div> }
export function RequestState({ loading, error, onRetry, children }) {
  if (loading) return <div className="request-state" role="status"><LoaderCircle className="spin" size={19} /> Loading information</div>
  if (error) return <div className="request-state error" role="alert"><AlertCircle size={20} /> <span>{error}</span><button type="button" className="secondary" onClick={onRetry}>Retry</button></div>
  return children
}
export function Metrics({ values }) {
  return <div className="metrics">{values.map(({ key, label, value, sub, icon: Icon, color }) => <div className={`metric panel ${color || ''}`} key={key || label}>
    <div className="metric-top"><span className="metric-label">{label}</span>{Icon && <span className={`metric-icon ${color || ''}`}><Icon size={19} aria-hidden="true" /></span>}</div>
    <strong>{valueText(value)}</strong>{sub && <small>{sub}</small>}
  </div>)}</div>
}
export function Progress({ value, max, label, color = 'blue' }) {
  const ratio = typeof value === 'number' && typeof max === 'number' && max > 0 ? value / max : null
  return <div className="progress-group"><div className="progress-label"><span>{label}</span><strong>{valueText(value)} / {valueText(max)}</strong></div>
    <div className="progress-track" role="img" aria-label={ratio == null ? `${label}: unavailable` : `${label}: ${Math.round(ratio * 100)} percent`}><span className={`progress-fill ${ratio > 1 ? 'red' : color}`} style={{ width: `${ratio == null ? 0 : Math.max(0, Math.min(100, ratio * 100))}%` }} /></div></div>
}
const currency = new Set(['cost','paid_cost','procurement_cost','estimated_required_cost','price_per_kg','commitment','committed','released','spent','remaining','amount','unit_price'])
function Fields({ value, column }) {
  if (typeof value === 'number' && currency.has(column)) return money(value)
  if (!value || typeof value !== 'object') return valueText(value)
  if (Array.isArray(value) && value.every(item => item !== null && typeof item !== 'object')) return valueText(value)
  return <details className="inline-record"><summary>{Array.isArray(value) ? `${value.length} records` : 'View details'}</summary><pre>{valueText(value)}</pre></details>
}
export function DataTable({ rows, columns, empty = 'No records available', searchable = false, pageSize = 12 }) {
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const [allColumns, setAllColumns] = useState(false)
  const actual = Array.isArray(rows) ? rows : []
  if (!actual.length) return <Empty title={empty} />
  const keys = [...new Set(actual.flatMap(row => Object.keys(row)))]
  const selected = columns ? [...new Set(columns)] : keys
  const extra = keys.filter(key => !selected.includes(key))
  const visible = allColumns ? [...selected, ...extra] : selected
  const filtered = actual.filter(row => !query || JSON.stringify(row).toLowerCase().includes(query.trim().toLowerCase()))
  const maxPage = Math.max(0, Math.ceil(filtered.length / pageSize) - 1)
  const current = Math.min(page, maxPage)
  const slice = filtered.slice(current * pageSize, (current + 1) * pageSize)
  return <div className="data-table">
    {(searchable || extra.length > 0) && <div className="table-tools">{searchable && <label className="search"><Search size={16} /><input aria-label="Search table records" placeholder="Search records…" value={query} onChange={e => { setQuery(e.target.value); setPage(0) }} /></label>}{extra.length > 0 && <button className="secondary small-button" type="button" onClick={() => setAllColumns(v => !v)}>{allColumns ? 'Essential columns' : `All fields (+${extra.length})`}</button>}</div>}
    {slice.length ? <div className="table-wrap" tabIndex="0" aria-label="Scrollable data table"><table><thead><tr>{visible.map(column => <th scope="col" key={column}>{labelFor(column)}</th>)}</tr></thead><tbody>{slice.map((row, index) => <tr key={`${row.id || row.camp || row.worker || row.fund || ''}-${current}-${index}`}>
      {visible.map(column => <td key={column}>{column === 'status' ? <Status value={row[column]} /> : <Fields value={row[column]} column={column} />}</td>)}
    </tr>)}</tbody></table></div> : <Empty title="No matching records" />}
    <div className="table-footer"><span>{filtered.length ? `${current * pageSize + 1}–${Math.min((current + 1) * pageSize, filtered.length)} of ${filtered.length}` : '0 records'}</span>{maxPage > 0 && <div><button type="button" className="icon-button" aria-label="Previous page" disabled={current === 0} onClick={() => setPage(current - 1)}><ChevronLeft size={16}/></button><span>{current + 1} / {maxPage + 1}</span><button type="button" className="icon-button" aria-label="Next page" disabled={current === maxPage} onClick={() => setPage(current + 1)}><ChevronRight size={16}/></button></div>}</div>
  </div>
}
export function Code({ value }) {
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState(false)
  async function copy() { try { await navigator.clipboard.writeText(valueText(value)); setCopied(true); setError(false) } catch { setError(true) } }
  return <div className="code-shell"><div className="code-toolbar"><span>{error ? 'Clipboard unavailable; select text manually' : 'Source data'}</span><button type="button" className="secondary small-button" onClick={copy}>{copied ? <Check size={14}/> : <Copy size={14}/>} {copied ? 'Copied' : 'Copy'}</button></div><pre className="code">{valueText(value)}</pre></div>
}
