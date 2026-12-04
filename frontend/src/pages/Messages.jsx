import { useRef, useState } from 'react'
import { CloudUpload, FileText, LoaderCircle, Search } from 'lucide-react'
import { Code, DataTable, Empty, Panel, Status, labelFor } from '../components/Data.jsx'

const statuses = ['accepted', 'partially_accepted', 'rejected', 'stale', 'conflicting', 'duplicate', 'irrelevant', 'unresolved', 'failed', 'mixed']

export function Messages({ data, submit, uploading, uploadResult }) {
  const input = useRef(null)
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [drag, setDrag] = useState(false)
  const rows = (data || []).filter(message => (!status || status === message.status) &&
    `${message.id} ${message.sender || ''} ${message.raw}`.toLowerCase().includes(query.trim().toLowerCase()))

  function handleChange(event) {
    const file = event.target.files?.[0]
    if (file) submit(file)
    event.target.value = ''
  }

  return <>
    <Panel title="Upload messages">
      <div className={`drop-zone ${drag ? 'drag' : ''}`} onDragOver={event => { event.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)} onDrop={event => {
          event.preventDefault()
          setDrag(false)
          if (event.dataTransfer.files?.[0]) submit(event.dataTransfer.files[0])
        }}>
        <CloudUpload size={27} className="upload-icon" aria-hidden="true" />
        <strong>Drop a message file here</strong>
        <span>UTF-8 text · Initial packs and live updates</span>
        <input ref={input} type="file" accept=".txt,text/plain" onChange={handleChange} hidden aria-label="Choose message file" />
        <button type="button" className="primary" onClick={() => input.current.click()} disabled={uploading}>
          {uploading && <LoaderCircle className="spin" size={16} />} {uploading ? 'Processing file' : 'Choose text file'}
        </button>
      </div>
      {uploadResult && <div className={`notice ${uploadResult.error ? 'error' : ''}`} role={uploadResult.error ? 'alert' : 'status'}>
        {uploadResult.error || <><Status value={uploadResult.outcome || uploadResult.status} />
          <span>Run {uploadResult.run_id} processed {uploadResult.source_count} source {uploadResult.source_count === 1 ? 'message' : 'messages'}.
            {uploadResult.rejected > 0 && ` ${uploadResult.rejected} operation${uploadResult.rejected === 1 ? '' : 's'} rejected.`}</span></>}
      </div>}
    </Panel>
    <Panel title="Source messages">
      <div className="local-filters">
        <label className="search"><Search size={17} /><input aria-label="Search messages" placeholder="Search messages" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label className="filter">Status <select value={status} onChange={event => setStatus(event.target.value)}><option value="">All statuses</option>
          {statuses.map(value => <option value={value} key={value}>{labelFor(value)}</option>)}
        </select></label>
      </div>
      {rows.length ? <div className="records">{rows.slice().reverse().map(message => <details className="record" key={message.id}>
        <summary><span className="record-icon"><FileText size={17} /></span><span className="record-title"><strong>{message.sender || message.filename || 'Unidentified sender'}</strong>
          <small>{[message.id, message.channel, message.date || message.received_at].filter(Boolean).join(' · ')}</small></span><Status value={message.status} /></summary>
        <div className="record-body"><p>{message.reason}</p><h3>Original message</h3><Code value={message.raw} />
          {message.claims?.length > 0 && <><h3>Extracted claims</h3><DataTable rows={message.claims} columns={['claim_type', 'property', 'action', 'value', 'status', 'reason', 'evidence', 'checks']} /></>}
        </div>
      </details>)}</div> : <Empty title={data?.length ? 'No matching messages' : 'No messages received'} />}
    </Panel>
  </>
}
