import { useEffect, useRef, useState } from 'react'
import { ChevronDown, ChevronRight, CloudUpload, Menu, RefreshCw, Waves, X, ShieldCheck, LoaderCircle } from 'lucide-react'
import { RequestState } from './components/Data.jsx'
import { groups, pages } from './navigation.js'
import { Messages } from './pages/Messages.jsx'
import { Operations } from './pages/Operations.jsx'
import { Overview } from './pages/Overview.jsx'
import { Exports, Trace, Updates, Validation } from './pages/System.jsx'
import { readHealth, request, uploadFile } from './services/api.js'

const pageDescriptions = {overview:'A unified view of the district relief response.',messages:'Ingest original field reports and inspect the decisions they produce.',shelter:'Allocate safe accommodation and essential shelter resources.',food:'Plan rations, procurement and camp distribution.',transport:'Coordinate vehicles, cargo loads and safe access.',medical:'Track medicine requirements and clinical schedules.',budget:'Monitor restricted funding and planned expenditure.',shifts:'Coordinate volunteer coverage and doctor assignments.',trace:'Inspect actual model calls and deterministic planning decisions.',validation:'Review binding rules, evidence and rejected operations.',updates:'Track message-driven changes across plan versions.',exports:'Download the current plan and complete execution trace.'}
const sectionRoutes = ['shelter', 'food', 'transport', 'medical', 'budget', 'shifts']
const route = () => Object.hasOwn(pages, location.hash.slice(1)) ? location.hash.slice(1) : 'overview'

function Sidebar({ active, drawer, hide, health }) {
  const [closed, setClosed] = useState({})
  return <>
    {drawer && <button className="drawer-backdrop" type="button" aria-label="Close navigation" onClick={hide} />}
    <aside id="sidebar-navigation" className={`sidebar ${drawer ? 'open' : ''}`} aria-label="ReliefOps navigation">
      <a className="brand" href="#overview" onClick={hide}><span className="brand-mark"><Waves size={26} aria-hidden="true" /></span>
        <span>ReliefOps <em>AI</em><small>Flood relief planning</small></span>
      </a>
      <button type="button" className="drawer-close icon-button" aria-label="Close navigation" onClick={hide}><X size={20} /></button>
      <nav aria-label="Main menu">{groups.map(group => <div className="nav-group" key={group.label}>
        <button type="button" aria-expanded={!closed[group.label]} onClick={() => setClosed(value => ({ ...value, [group.label]: !value[group.label] }))}>
          {group.label}{closed[group.label] ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
        </button>
        {!closed[group.label] && <div className="nav-links">{group.items.map(({ id, label, icon: Icon }) => <a
          key={id} href={`#${id}`} onClick={hide} className={active === id ? 'active' : ''} aria-current={active === id ? 'page' : undefined}>
          <Icon size={18} aria-hidden="true" />{label}
        </a>)}</div>}
      </div>)}</nav>
      <div className="sidebar-footer"><ShieldCheck size={18}/><div><strong>Evidence-led planning</strong><small>{health?.model_configured ? "Model configured" : health ? "Model key required" : "Backend status unavailable"}</small></div></div>
    </aside>
  </>
}

function useResource(path, refresh) {
  const [response, setResponse] = useState({ path, data: null, error: null, loading: true })
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => {
      controller.abort()
      setResponse(previous => previous.path === path ? { ...previous, error: 'The backend did not respond.', loading: false } : previous)
    }, 10000)
    setResponse(previous => ({ path, data: previous.path === path ? previous.data : null, error: null, loading: true }))
    request(path, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setResponse({ path, data, error: null, loading: false })
    }).catch(error => {
      if (!controller.signal.aborted) setResponse(previous => ({ path, data: previous.path === path ? previous.data : null, error: error.message, loading: false }))
    }).finally(() => clearTimeout(timer))
    return () => { clearTimeout(timer); controller.abort() }
  }, [path, refresh])
  return response.path === path ? response : { data: null, error: null, loading: true }
}

function useHealth(refresh) {
  const [health, setHealth] = useState(undefined)
  useEffect(() => {
    const controller = new AbortController()
    const update = () => readHealth(AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]))
      .then(value => { if (!controller.signal.aborted) setHealth(value) })
      .catch(() => { if (!controller.signal.aborted) setHealth(null) })
    update()
    const interval = setInterval(update, 15000)
    return () => { clearInterval(interval); controller.abort() }
  }, [refresh])
  return health
}

export function App() {
  const [active, setActive] = useState(route)
  const [drawer, setDrawer] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [uploadResult, setUploadResult] = useState(null)
  const [uploading, setUploading] = useState(false)
  const uploadingNow = useRef(false)
  const health = useHealth(refresh)
  const [lastUpload, setLastUpload] = useState(null)
  const path = sectionRoutes.includes(active) ? `plan/${active}` : ['overview', 'exports'].includes(active) ? 'dashboard' : active
  const { data, error, loading } = useResource(path, refresh)
  const page = pages[active]
  const reload = () => setRefresh(version => version + 1)
  const goToUpload = () => { location.hash = 'messages'; setDrawer(false) }

  useEffect(() => {
    const onRoute = () => { setActive(route()); setDrawer(false); window.scrollTo(0, 0) }
    const onKey = event => { if (event.key === 'Escape') setDrawer(false) }
    window.addEventListener('hashchange', onRoute)
    window.addEventListener('keydown', onKey)
    return () => { window.removeEventListener('hashchange', onRoute); window.removeEventListener('keydown', onKey) }
  }, [])

  useEffect(() => {
    const interval = setInterval(() => { if (!uploadingNow.current && !document.hidden) setRefresh(v => v + 1) }, 15000)
    return () => clearInterval(interval)
  }, [])

  useEffect(() => { document.title = `${page.label} | ReliefOps AI` }, [page.label])

  async function submit(file) {
    if (uploadingNow.current) return
    if (!file.name.toLowerCase().endsWith('.txt') && file.type !== 'text/plain') {
      setUploadResult({ error: 'Choose a UTF-8 text file with a .txt extension.' })
      return
    }
    uploadingNow.current = true
    setUploadResult(null)
    setUploading(true)
    setLastUpload(file.name)
    try {
      setUploadResult(await uploadFile(file))
    } catch (failure) {
      setUploadResult({ error: failure.message })
    } finally {
      uploadingNow.current = false
      setUploading(false)
      reload()
    }
  }

  let content
  if (active === 'overview') content = <Overview data={data} onUpload={goToUpload} />
  else if (active === 'messages') content = <Messages data={data} submit={submit} uploading={uploading} uploadResult={uploadResult} lastUpload={lastUpload} />
  else if (sectionRoutes.includes(active)) content = <Operations key={active} data={data} area={active} />
  else if (active === 'trace') content = <Trace data={data} />
  else if (active === 'validation') content = <Validation data={data} />
  else if (active === 'updates') content = <Updates data={data} />
  else content = <Exports data={data} />

  return <div className="app-frame">
    <a href="#main-content" className="skip" onClick={event => { event.preventDefault(); document.getElementById('main-content').focus() }}>Skip to main content</a>
    <Sidebar active={active} drawer={drawer} hide={() => setDrawer(false)} health={health} />
    <div className="workspace">
      <header className="topbar">
        <div className="topbar-left"><button className="icon-button mobile-menu" type="button" onClick={() => setDrawer(value => !value)} aria-expanded={drawer} aria-label="Open navigation" aria-controls="sidebar-navigation"><Menu size={22} /></button>
          <nav className="breadcrumbs" aria-label="Breadcrumb"><span>{page.group}</span><ChevronRight size={14} aria-hidden="true" /><strong>{page.label}</strong></nav></div>
        <div className="topbar-actions">
          <span className={`connection ${health ? 'online' : health === null ? 'offline' : ''}`} role="status" title={health && !health.model_configured ? 'Backend connected. Model credential missing.' : undefined}>
            <i aria-hidden="true" /><span className="connection-copy">{health ? 'Backend connected' : health === null ? 'Backend unavailable' : 'Checking backend'}</span></span>
          <button type="button" className="icon-button" aria-label="Refresh data" title="Refresh data" onClick={reload} disabled={loading}><RefreshCw size={17} /></button>
          {active !== 'messages' && <button className="primary" type="button" onClick={goToUpload} aria-label="Upload messages"><CloudUpload size={17} /><span className="upload-label">Upload messages</span></button>}
        </div>
      </header>
      <main className="main-content" id="main-content" tabIndex="-1">
        <div className="page-heading"><div><span className="eyebrow">RELIEFOPS WORKSPACE / {page.group.toUpperCase()}</span><h1>{active === 'overview' ? 'Operations Dashboard' : page.label}</h1><p>{pageDescriptions[active]}</p></div><div className="page-heading-status">{uploading ? <span className="live-pill"><LoaderCircle className="spin" size={15}/> Processing message</span> : <span className="live-pill"><i/> {health ? 'Live workspace' : 'Local workspace'}</span>}</div></div>
        {health && !health.model_configured && <div className="attention-strip"><ShieldCheck size={19}/><div><strong>Model credentials not configured</strong><small>Set the provider key in the backend .env file before processing messages.</small></div></div>}
        {error && data && <p className="muted-note">Showing the last fetched data. Refresh to retrieve the latest committed state.</p>}
        {active === 'overview' || active === 'messages' ? <>
          <RequestState loading={loading && !data} error={error} onRetry={reload} />{content}
        </> : <><RequestState loading={loading && !data} error={error} onRetry={reload} />{(!error || data) && (!loading || data) && content}</>}
      </main>
    </div>
  </div>
}
