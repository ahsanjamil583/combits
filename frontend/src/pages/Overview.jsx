import { Banknote, Boxes, CalendarDays, ChartNoAxesCombined, CircleGauge, Layers3, ShieldCheck, Tent, UsersRound } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { DataTable, Empty, Metrics, Panel, Status, valueText } from '../components/Data.jsx'

function CompareChart({ records, label, keys, labels }) {
  return <div className="chart" role="img" aria-label={label}>
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={records} margin={{ left: -10, right: 10, bottom: 4, top: 10 }}>
        <CartesianGrid vertical={false} stroke="#E5E9F3" strokeDasharray="4 4" />
        <XAxis dataKey="name" tick={{ fontSize: 12, fill: '#475569' }} tickLine={false} axisLine={false} />
        <YAxis tick={{ fontSize: 12, fill: '#475569' }} tickLine={false} axisLine={false} width={72} tickFormatter={value => new Intl.NumberFormat(undefined, { notation: 'compact' }).format(value)} />
        <Tooltip cursor={{ fill: '#F1F5FF' }} formatter={valueText} />
        <Bar dataKey={keys[0]} name={labels[0]} fill="#C7D8F8" radius={[5, 5, 0, 0]} maxBarSize={34} />
        <Bar dataKey={keys[1]} name={labels[1]} fill="#2563EB" radius={[5, 5, 0, 0]} maxBarSize={34} />
      </BarChart>
    </ResponsiveContainer>
    <div className="chart-key"><span><i />{labels[0]}</span><span><i />{labels[1]}</span></div>
  </div>
}

export function Overview({ data, onUpload }) {
  const plan = data?.plan
  const dates = plan?.operation_dates || []
  const shelter = plan?.areas?.shelter?.summary
  const food = plan?.areas?.food?.summary
  const budget = plan?.areas?.budget?.summary
  const shifts = plan?.areas?.shifts?.summary
  const usage = data?.usage
  const camps = plan?.areas?.shelter?.tables?.camps || []
  const funds = plan?.areas?.budget?.tables?.funds || []
  const checks = plan?.validation || []
  const held = checks.filter(check => check.status === 'violation' || check.status === 'unresolved').length

  return <>
    <section className="banner">
      <div className="banner-content">
        <div className="banner-context"><CalendarDays size={17} aria-hidden="true" />
          {dates.length ? `${dates[0]} – ${dates.at(-1)}` : 'Flood relief operations'}</div>
        <h2>Relief operation overview</h2>
        <p>{plan ? `Plan version ${plan.version} · ${dates.length || 'No confirmed'} operation ${dates.length === 1 ? 'day' : 'days'}`
          : 'Upload a district message pack to build your relief plan.'}</p>
        {plan ? <Status value={plan.status} /> : <button className="primary" type="button" onClick={onUpload}>Upload message pack</button>}
      </div>
    </section>
    <Metrics values={[
      { label: 'Displaced families', value: shelter?.families, sub: shelter?.population != null ? `${valueText(shelter.population)} people` : undefined, icon: UsersRound },
      { label: 'Shelter capacity', value: shelter?.capacity, sub: shelter ? `${valueText(shelter.camps)} camps` : undefined, icon: Tent, color: 'indigo' },
      { label: 'Rations required (kg)', value: food?.required_kg, sub: food ? `${valueText(food.delivered_kg)} kg scheduled` : undefined, icon: Boxes, color: 'amber' },
      { label: 'Released funding', value: budget?.released, sub: budget ? `${valueText(budget.spent)} spent` : undefined, icon: Banknote, color: 'green' },
      { label: 'Staff assigned', value: shifts ? shifts.volunteers + shifts.doctors : null, sub: shifts ? `${shifts.covered_shifts} of ${shifts.total_shifts} shifts covered` : undefined, icon: Layers3, color: 'indigo' },
    ]} />
    <div className="panel-grid">
      <Panel title="Camp occupancy" className="chart-panel">
        {camps.length ? <CompareChart label="Camp occupancy and capacity" records={camps.map(camp => ({ ...camp, name: camp.camp }))}
          keys={['capacity', 'population']} labels={['Capacity', 'Assigned people']} /> : <Empty title="Awaiting camp data" />}
      </Panel>
      <Panel title="Funding by pool" className="chart-panel">
        {funds.length ? <CompareChart label="Released and spent funding by account" records={funds.map(fund => ({ ...fund, name: fund.fund }))}
          keys={['released', 'spent']} labels={['Released', 'Spent']} /> : <Empty title="Awaiting funding data" />}
      </Panel>
    </div>
    <div className="panel-grid overview-lower">
      <Panel title="Recent messages" action={<a className="text-link" href="#messages">Open message center</a>}>
        <DataTable rows={data?.recent_messages} columns={['sender', 'date', 'status', 'reason']} empty="No messages received" />
      </Panel>
      <Panel title="Validation and model usage" action={<a className="text-link" href="#trace">View trace</a>}>
        <dl className="summary-list">
          <div><dt><ShieldCheck size={17} />Plan status</dt><dd><Status value={plan?.status} /></dd></div>
          <div><dt><CircleGauge size={17} />Checks requiring review</dt><dd>{plan ? held : '—'}</dd></div>
          <div><dt><ChartNoAxesCombined size={17} />Model attempts</dt><dd>{valueText(usage?.calls)}</dd></div>
          <div><dt><Boxes size={17} />Reported tokens</dt><dd>{valueText(usage?.reported_tokens?.total_tokens)}</dd></div>
        </dl>
      </Panel>
    </div>
  </>
}
