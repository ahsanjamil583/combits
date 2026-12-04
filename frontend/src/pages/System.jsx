import { useState } from 'react'
import { AlertTriangle, Clock3, CodeXml, Download, FileJson, FileText } from 'lucide-react'
import { apiUrl } from '../services/api.js'
import { Code, DataTable, Empty, Metrics, Panel, Status, labelFor, valueText } from '../components/Data.jsx'
import { pages } from '../navigation.js'

const allAreas = ['reading', 'shelter', 'food', 'transport', 'medical', 'budget', 'shifts']

function tokens(usage, key) {
  const value = usage?.reported_tokens?.[key]
  const absent = usage?.calls_missing_usage?.[key]
  return absent ? `${valueText(value)} (${absent} missing)` : value
}

export function Trace({ data }) {
  const [run, setRun] = useState('')
  const [area, setArea] = useState('')
  const calls = (data?.model_calls || []).filter(call => (!run || call.run_id === Number(run)) && (!area || call.area === area))
  const events = (data?.events || []).filter(event => (!run || event.run_id === Number(run)) &&
    (!area || event.payload?.area === area || event.payload?.recalculated_areas?.includes(area)))
  const usage = data?.cumulative_usage
  const runs = data?.runs || []
  return <>
    <Metrics values={[
      { label: 'Model attempts', value: usage?.calls, icon: CodeXml },
      { label: 'Reported input tokens', value: tokens(usage, 'input_tokens') },
      { label: 'Reported output tokens', value: tokens(usage, 'output_tokens') },
      { label: 'Reported total tokens', value: tokens(usage, 'total_tokens') },
    ]} />
    <Panel title="Token usage by run"><DataTable rows={runs.map(item => ({ id: item.id, kind: item.kind,
      status: item.status, calls: item.usage.calls, input_tokens: tokens(item.usage, 'input_tokens'),
      output_tokens: tokens(item.usage, 'output_tokens'), total_tokens: tokens(item.usage, 'total_tokens') }))} empty="No execution runs" /></Panel>
    <Panel title="Model calls">
      <div className="local-filters"><label className="filter">Run <select value={run} onChange={event => setRun(event.target.value)}>
        <option value="">All runs</option>{runs.map(item => <option key={item.id} value={item.id}>Run {item.id} · {labelFor(item.kind)}</option>)}
      </select></label><label className="filter">Area <select value={area} onChange={event => setArea(event.target.value)}>
        <option value="">All areas</option>{allAreas.map(value => <option key={value} value={value}>{labelFor(value)}</option>)}
      </select></label></div>
      {calls.length ? <div className="records">{calls.map(call => <details className="record" key={call.number}>
        <summary><span className="record-icon"><CodeXml size={17} /></span><span className="record-title">
          <strong>Call {call.number} · {call.model || 'Model unreported'}</strong>
          <small>Run {call.run_id} · {labelFor(call.area)} · {call.duration_seconds == null ? 'Duration unavailable' : `${valueText(call.duration_seconds)} s`}</small>
        </span><Status value={call.status} /></summary>
        <div className="record-body"><DataTable rows={[{ input_tokens: call.input_tokens, output_tokens: call.output_tokens,
          total_tokens: call.total_tokens, requested_model: call.requested_model, http_status: call.http_status, error: call.error }]} />
          <h3>Complete input</h3><Code value={call.input} /><h3>Complete output</h3><Code value={call.output} />
        </div>
      </details>)}</div> : <Empty title="No matching model calls" />}
    </Panel>
    <Panel title="Deterministic decisions">
      {events.length ? <div className="records">{events.map(event => <details className="record" key={event.id}>
        <summary><span className="record-icon"><FileText size={17} /></span><span className="record-title"><strong>{labelFor(event.event)}</strong>
          <small>Run {event.run_id} · {event.created_at} UTC</small></span></summary>
        <div className="record-body"><Code value={event.payload} /></div>
      </details>)}</div> : <Empty title="No matching decision entries" />}
    </Panel>
  </>
}

export function Validation({ data }) {
  const rejected = data?.proposals?.filter(proposal => proposal.status === 'rejected') || []
  const unresolved = data?.checks?.filter(check => check.status === 'unresolved' || check.status === 'violation') || []
  return <>
    <div className="section-tools"><Status value={data?.status} /></div>
    <Metrics values={[
      { label: 'Active rules', value: data?.constraints?.filter(item => item.status === 'accepted').length },
      { label: 'Checks requiring review', value: unresolved.length, icon: AlertTriangle, color: 'amber' },
      { label: 'Rejected proposals', value: rejected.length },
    ]} />
    <Panel title="Rejected operations"><DataTable rows={rejected} columns={['source_id', 'area', 'action', 'record', 'reason', 'evidence', 'checks']} empty="No rejected operations" /></Panel>
    <Panel title="Plan validation"><DataTable rows={data?.checks} columns={['area', 'property', 'status', 'actual', 'permitted', 'source_id', 'source_ids', 'reason', 'evidence']} empty="No validation results" /></Panel>
    <Panel title="Extracted constraints"><DataTable rows={data?.constraints} columns={['id', 'area', 'target', 'property', 'operator', 'value', 'hardness', 'status', 'source_id', 'evidence', 'reason']} empty="No constraints recorded" /></Panel>
    <Panel title="Proposal history"><DataTable rows={data?.proposals} columns={['source_id', 'area', 'action', 'status', 'reason', 'affected_areas', 'checks']} empty="No proposed operations" /></Panel>
  </>
}

export function Updates({ data }) {
  if (!data?.length) return <Panel><Empty title="No updates processed" /></Panel>
  return <Panel title="Execution history"><div className="records">{data.slice().reverse().map(run => <details className="record" key={run.id}>
    <summary><span className="record-icon"><Clock3 size={17} /></span><span className="record-title"><strong>Run {run.id} · {run.filename}</strong>
      <small>{labelFor(run.kind)} · {run.started_at} UTC · {valueText(run.duration_seconds)} s</small></span><Status value={run.outcome} /></summary>
    <div className="record-body"><DataTable rows={[{ plan_version: run.plan_version, model_calls: run.usage.calls, model_areas: run.model_areas,
      recalculated_areas: run.affected_areas, rejected: run.rejected, error: run.error }]} />
      <h3>Before and after by area</h3><DataTable rows={Object.entries(run.differences || {}).map(([area, change]) => ({ ...change, area: pages[area]?.label || area }))} empty="No plan differences" />
    </div>
  </details>)}</div></Panel>
}

export function Exports({ data }) {
  return <div className="panel-grid">{[
    { id: 'plan', title: 'Final plan', icon: FileText, description: 'The latest plan, calculations, shortages and validation results.', available: !!data?.plan },
    { id: 'trace', title: 'Full execution trace', icon: FileJson, description: 'All model attempts, reported token usage, deterministic decisions and run history.', available: true },
  ].map(({ id, title, icon: Icon, description, available }) => <Panel key={id} title={title}>
    <div className="export-card"><span className="metric-icon"><Icon size={23} /></span><p>{description}</p>
      <div className="export-actions">{['json', 'txt'].map(type => available
        ? <a className={type === 'json' ? 'primary' : 'secondary'} key={type} href={apiUrl(`exports/${id}?format=${type}`)} download><Download size={16} /> Download {type.toUpperCase()}</a>
        : <span className="disabled-button" key={type}>{type.toUpperCase()} unavailable</span>)}</div>
    </div>
  </Panel>)}</div>
}
