import { useRef, useState } from 'react'
import { CloudUpload, FileText, LoaderCircle, Search, CheckCircle2, AlertTriangle, ShieldCheck, ArrowRight } from 'lucide-react'
import { Code, DataTable, Empty, Panel, Status, Metrics, labelFor, valueText } from '../components/Data.jsx'

const statuses = ['accepted', 'partially_accepted', 'rejected', 'stale', 'conflicting', 'duplicate', 'irrelevant', 'unresolved', 'failed', 'mixed']

export function Messages({ data, submit, uploading, uploadResult, lastUpload }) {
  const input = useRef(null)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [drag, setDrag] = useState(false)
  const all = data || []
  const rejected = message => message.status === "rejected" || message.claims?.some(c => c.status === "rejected")
  const stale = message => message.status === "stale" || message.claims?.some(c => c.status === "stale")
  const rows = all.filter(message => (!status || (status === "rejected" ? rejected(message) : status === "stale" ? stale(message) : status === message.status)) &&
    `${message.id} ${message.sender || ''} ${message.raw} ${message.reason || ''}`.toLowerCase().includes(query.trim().toLowerCase()))

  function handleChange(event) {
    const file = event.target.files?.[0]
    if (file) submit(file)
    event.target.value = ''
  }

  return <>
    <Panel title="Ingest a source file" subtitle="One pipeline for the initial message pack and every subsequent update">
      <div className={`drop-zone ${drag ? 'drag' : ''}`} onDragOver={event => { event.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)} onDrop={event => {
          event.preventDefault()
          setDrag(false)
          if (!uploading && event.dataTransfer.files?.[0]) submit(event.dataTransfer.files[0])
        }}>
        <span className="upload-illustration"><CloudUpload size={31} className="upload-icon" aria-hidden="true" /></span>
        <strong>{uploading ? `Processing ${lastUpload || "message file"}` : "Drop a message file here"}</strong>
        <span>{uploading ? "Reading, planning and checking constraints. Do not upload again." : "UTF-8 text (.txt) · The original content is preserved"}</span>
        <input ref={input} type="file" accept=".txt,text/plain" onChange={handleChange} hidden aria-label="Choose message file" />
        <button type="button" className="primary" onClick={() => input.current.click()} disabled={uploading}>
          {uploading && <LoaderCircle className="spin" size={16} />} {uploading ? 'Processing file' : 'Choose text file'}
        </button>
      </div>
      <p className="muted-note upload-note"><ShieldCheck size={16}/> The same ingestion pipeline reads English and Roman Urdu without manual area hints.</p>
      {uploadResult && <div className={`notice ${uploadResult.error ? 'error' : ''}`} role={uploadResult.error ? 'alert' : 'status'}>
        {uploadResult.error || <><Status value={uploadResult.outcome || uploadResult.status} />
          <span>Run {uploadResult.run_id} processed {uploadResult.source_count} source {uploadResult.source_count === 1 ? 'message' : 'messages'}.
            {uploadResult.rejected > 0 && ` ${uploadResult.rejected} operation${uploadResult.rejected === 1 ? '' : 's'} rejected.`}</span></>}
      </div>}
      {uploadResult && !uploadResult.error && <div className="upload-summary"><Metrics values={[{label:'Accepted facts',value:uploadResult.accepted_facts},{label:'Active constraints',value:uploadResult.active_constraints},{label:'Elapsed time',value:uploadResult.elapsed_seconds==null?null:`${valueText(uploadResult.elapsed_seconds)} s`},{label:'Current plan',value:uploadResult.current_plan_version ?? uploadResult.plan_version}]}/>{uploadResult.warnings?.map((warning,i)=><div className="notice" key={i}>{warning}</div>)}<a href="#trace" className="text-link">Inspect this execution <ArrowRight size={15}/></a></div>}
    </Panel>
    <Metrics values={[{label:'Source messages',value:data?all.length:null,icon:FileText},{label:'Accepted messages',value:data?all.filter(m=>m.status==='accepted').length:null,icon:CheckCircle2,color:'green'},{label:'Messages with rejected claims',value:data?all.filter(rejected).length:null,icon:AlertTriangle,color:'amber'},{label:'Messages with stale claims',value:data?all.filter(stale).length:null,icon:ShieldCheck,color:'indigo'}]}/>
    <Panel title="Source messages" subtitle={`${rows.length} matching records · open any message for source evidence`}>
      <div className="local-filters">
        <label className="search"><Search size={17} /><input aria-label="Search messages" placeholder="Search messages" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label className="filter">Status <select value={status} onChange={event => setStatus(event.target.value)}><option value="">All statuses</option>
          {statuses.map(value => <option value={value} key={value}>{labelFor(value)}</option>)}
        </select></label>
      </div>
      {rows.length ? <div className="records">{rows.slice().reverse().map(message => <details className="record" key={message.id}>
        <summary><span className="record-icon"><FileText size={17} /></span><span className="record-title"><strong>{message.sender || message.filename || 'Unidentified sender'}</strong>
          <small>{[message.id, message.channel, message.date || message.received_at].filter(Boolean).join(' · ')}</small><small className="message-preview">{message.reason}</small></span><div className="status-stack"><Status value={message.status} />{message.status!=="rejected"&&rejected(message)&&<Status value="rejected"/>}{message.status!=="stale"&&stale(message)&&<Status value="stale"/>}</div></summary>
        <div className="record-body"><div className="decision-reason"><strong>Decision reason</strong><p>{message.reason || "No reason recorded"}</p></div><h3>Original message</h3><Code value={message.raw} />
          {message.claims?.length > 0 && <><h3>Extracted claims</h3><DataTable rows={message.claims} columns={['claim_type', 'property', 'action', 'value', 'status', 'reason', 'evidence', 'checks']} /></>}
        </div>
      </details>)}</div> : <Empty title={data?.length ? 'No matching messages' : 'No messages received'} />}
    </Panel>
  </>
}
