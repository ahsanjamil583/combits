import { useMemo, useState } from 'react'
import { ArrowRight, AlertTriangle, CalendarDays, Tent, Truck, Banknote, HeartPulse, UsersRound, Boxes } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { DataTable, Empty, Metrics, Panel, Status, Progress, labelFor, money, valueText } from '../components/Data.jsx'

const order = {
  camps: ['camp', 'capacity', 'families', 'population', 'available_capacity', 'groups', 'source_ids'],
  camp_schedule: ['date', 'camp', 'capacity', 'families', 'population', 'available_capacity', 'groups', 'source_ids'],
  bedding: ['camp', 'date', 'required', 'stock', 'purchased', 'cost', 'unfunded', 'source_ids'],
  distributions: ['camp', 'date', 'required_kg', 'delivered_kg', 'unmet_kg', 'remaining_stock_kg', 'source_ids'],
  procurement: ['date', 'supplier', 'camp', 'price_per_kg', 'purchased_kg', 'cost', 'status', 'source_ids'],
  trips: ['date', 'camp', 'item', 'vehicle_id', 'vehicle_kind', 'route', 'route_verified', 'cargo_kg', 'capacity_kg', 'capabilities', 'cost', 'source_ids'],
  vehicles: ['vehicle', 'vehicle_kind', 'available', 'capacity_kg', 'capabilities', 'trips_per_vehicle_day', 'cost', 'routes', 'source_ids'],
  funds: ['fund', 'categories', 'commitment', 'released', 'spent', 'remaining', 'release_schedule', 'source_ids'],
  purchases: ['date', 'fund', 'category', 'camp', 'item', 'funded_quantity', 'cost', 'source_ids'],
  slots: ['date', 'camp', 'start', 'end', 'end_date', 'needed', 'staff', 'shortage', 'source_ids'],
  assignments: ['date', 'camp', 'worker', 'role', 'start', 'end', 'end_date', 'hours', 'planning_id', 'source_ids'],
  appointments: ['date', 'camp', 'worker', 'available_from', 'available_until', 'start', 'end', 'end_date', 'hours', 'status', 'source_ids'],
}

const titles = { camps: 'Latest camp allocations', camp_schedule: 'Daily camp occupancy', bedding: 'Bedding and supplies', distributions: 'Camp distribution',
  procurement: 'Supplier quotes and procurement', trips: 'Delivery schedule', vehicles: 'Available vehicles',
  fleet_requirements: 'Trip and vehicle requirements', appointments: 'Doctor availability and assignments',
  route_restrictions: 'Route and access restrictions', medicines: 'Medicine requirements',
  medical_restrictions: 'Medicine handling restrictions', medical_deliveries: 'Medicine deliveries', funds: 'Donor accounts',
  purchases: 'Dated expenses', transfers: 'Transfers', slots: 'Camp staffing by shift', assignments: 'Staff assignments' }

const moneyKeys = new Set(['committed','released','spent','remaining','procurement_cost','estimated_required_cost','paid_cost'])
const icons = {shelter:Tent,food:Boxes,transport:Truck,medical:HeartPulse,budget:Banknote,shifts:UsersRound}
const descriptions = {shelter:'Capacity, family allocation and protected spaces',food:'Ration demand, procurement and daily distribution',transport:'Fleet availability, cargo and route compatibility',medical:'Medicine requirements, cold chain and clinical availability',budget:'Restricted donor accounts and dated expenditure',shifts:'Camp coverage, staff assignments and working hours'}
function AreaVisual({ area, tables, summary, day }) {
  if (area === 'shelter') {
    const camps = day ? (tables.camp_schedule || []).filter(row=>row.date===day) : tables.camps || []
    return camps.length ? <div className="detail-grid">{camps.map((camp,i)=><Panel key={i} className="entity-card"><div className="entity-heading"><span className="metric-icon"><Tent size={21}/></span><div><h3>{camp.camp}</h3><small>{valueText(camp.families)} families · {valueText(camp.available_capacity)} free places</small></div>{camp.held&&<Status value="held"/>}</div><Progress label="Occupancy" value={camp.population} max={camp.capacity}/>{camp.groups?.map((group,j)=><div className="group-row" key={j}><span>{group.group}</span><strong>{valueText(group.population)} people</strong><span className="mini-label">{group.separate?'Separate section':'Shared allocation'}</span></div>)}</Panel>)}</div> : null
  }
  if (area === 'food') {
    const daily = Object.values((tables.distributions || []).reduce((acc,row)=>{const d=acc[row.date] ||= {date:row.date,required:0,scheduled:0};d.required+=row.required_kg||0;d.scheduled+=row.delivered_kg||0;return acc},{}))
    return daily.length ? <Panel title="Daily ration coverage" subtitle="Camp allocations, grouped by operation day (kg)"><div className="chart large-chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={daily}><CartesianGrid vertical={false} stroke="#E5E9F3" strokeDasharray="4 4"/><XAxis dataKey="date" tick={{fontSize:11}}/><YAxis tick={{fontSize:11}}/><Tooltip/><Bar dataKey="required" name="Required (kg)" fill="#C7D8F8" radius={[5,5,0,0]}/><Bar dataKey="scheduled" name="Scheduled (kg)" fill="#2563EB" radius={[5,5,0,0]}/></BarChart></ResponsiveContainer></div><Progress label="Overall ration coverage" value={summary.delivered_kg} max={summary.required_kg}/></Panel>:null
  }
  if (area === 'transport') return tables.vehicles?.length ? <div className="detail-grid">{tables.vehicles.map((v,i)=><Panel key={i} className="entity-card"><div className="entity-heading"><span className="metric-icon"><Truck size={21}/></span><div><h3>{v.vehicle}</h3><small>{labelFor(v.vehicle_kind)} · {valueText(v.available)} available</small></div></div><div className="entity-stat"><strong>{valueText(v.capacity_kg)} kg</strong><span>Maximum load per vehicle</span></div><div className="entity-meta"><span>Trip cost</span><strong>{money(v.cost)||'—'}</strong></div><div className="entity-meta"><span>Capabilities</span><strong>{valueText(v.capabilities)}</strong></div><div className="entity-meta"><span>Trips per vehicle / day</span><strong>{valueText(v.trips_per_vehicle_day)}</strong></div></Panel>)}</div>:null
  if (area === 'budget') return tables.funds?.length ? <div className="detail-grid">{tables.funds.map((f,i)=><Panel key={i} className="entity-card"><div className="entity-heading"><span className="metric-icon green"><Banknote size={21}/></span><div><h3>{f.fund}</h3><small>Restricted donor account</small></div></div><div className="entity-stat"><strong>{money(f.commitment)||'—'}</strong><span>Committed funds</span></div><Progress label="Released cash used" value={f.spent} max={f.released} color="green"/><div className="entity-meta"><span>Remaining released balance</span><strong>{money(f.remaining)||'—'}</strong></div><div className="entity-meta"><span>Permitted categories</span><strong>{valueText(f.categories)}</strong></div></Panel>)}</div>:null
  if (area === 'medical') return tables.appointments?.length ? <Panel title="Clinical schedule" subtitle="Doctor availability and scheduled camp visits"><div className="schedule-grid">{tables.appointments.filter(row=>!day||row.date===day).map((r,i)=><div key={i} className="schedule-card"><span className="schedule-date"><CalendarDays size={15}/>{r.date}</span><strong>{r.worker}</strong><small>{r.camp||'Camp not assigned'}</small><div>{r.start&&r.end?`${r.start} – ${r.end}`:'No confirmed slot'}</div><small>Available until {valueText(r.available_until)}</small><Status value={r.status}/></div>)}</div></Panel>:null
  if (area === 'shifts') return tables.slots?.length ? <Panel title="Daily staffing board" subtitle="Required and allocated volunteers in each shift"><div className="schedule-grid">{tables.slots.filter(row=>!day||row.date===day).map((r,i)=><div key={i} className="schedule-card"><span className="schedule-date"><CalendarDays size={15}/>{r.date}</span><strong>{r.camp}</strong><small>{r.start} – {r.end}{r.end_date&&r.end_date!==r.date?' (next day)':''}</small><Progress label="Volunteers" value={r.staff} max={r.needed} color={r.shortage?'amber':'green'}/><Status value={r.shortage?'shortages':'scheduled'}/></div>)}</div></Panel>:null
  return null
}
export function Operations({ data, area }) {
  const [day, chooseDay] = useState('')
  const days = useMemo(() => data ? [...new Set(Object.values(data.tables || {}).flat().map(row => row.date).filter(Boolean))].sort() : [], [data])
  if (!data) return <Panel><Empty title="No relief plan available">Upload a message pack to populate this area.<br/><a className="primary" href="#messages">Open message center <ArrowRight size={15}/></a></Empty></Panel>
  const tables=data.tables||{}, summary=data.summary||{}, activeDay=days.includes(day)?day:'', Icon=icons[area]||Boxes
  const shortages=(data.shortages||[]).filter(row=>!activeDay||!row.date||row.date===activeDay)
  return <>
    <div className="operation-header panel"><span className="operation-icon"><Icon size={27}/></span><div><h2>{descriptions[area]}</h2><p>Source-backed plan · summary covers the complete operation</p></div><Status value={data.status}/>{days.length > 1 && <label className="filter">Date <select value={activeDay} onChange={event => chooseDay(event.target.value)}><option value="">All dates</option>{days.map(date => <option key={date} value={date}>{date}</option>)}</select></label>}</div>
    <Metrics values={Object.entries(summary).map(([key, value]) => ({ key, label: labelFor(key), value:moneyKeys.has(key)?money(value):value }))} />
    {shortages.length>0&&<div className="attention-strip"><AlertTriangle size={20}/><div><strong>{shortages.length} recorded resource gaps or follow-up items</strong><small>See the shortage report below for evidence and required actions.</small></div><button className="secondary" type="button" onClick={()=>document.getElementById('area-shortages')?.scrollIntoView({behavior:'smooth'})}>Review shortages <ArrowRight size={15}/></button></div>}
    <AreaVisual area={area} tables={tables} summary={summary} day={activeDay}/>
    {Object.entries(tables).map(([name, rows]) => <Panel title={titles[name] || labelFor(name)} subtitle={`${rows.filter(row=>!activeDay||!row.date||row.date===activeDay).length} records${activeDay?' · '+activeDay:''}`} key={name}>
      <DataTable rows={rows.filter(row => !activeDay || !row.date || row.date === activeDay)} columns={order[name]} searchable={rows.length>8} />
    </Panel>)}
    <div id="area-shortages"><Panel title="Shortages and follow-up" subtitle="Unmet requirements and decisions that require confirmation"><DataTable rows={shortages} empty="No shortages recorded" searchable={shortages.length>8}/></Panel></div>
  </>
}
