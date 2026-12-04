import { useMemo, useState } from 'react'
import { DataTable, Empty, Metrics, Panel, Status, labelFor } from '../components/Data.jsx'

const order = {
  camps: ['camp', 'capacity', 'families', 'population', 'available_capacity', 'groups', 'source_ids'],
  camp_schedule: ['date', 'camp', 'capacity', 'families', 'population', 'available_capacity', 'groups', 'source_ids'],
  bedding: ['camp', 'date', 'required', 'stock', 'purchased', 'cost', 'unfunded', 'source_ids'],
  distributions: ['camp', 'date', 'required_kg', 'delivered_kg', 'unmet_kg', 'remaining_stock_kg', 'source_ids'],
  procurement: ['date', 'supplier', 'camp', 'price_per_kg', 'purchased_kg', 'cost', 'free_delivery', 'status', 'source_ids'],
  trips: ['date', 'camp', 'item', 'vehicle_id', 'vehicle_kind', 'route', 'route_verified', 'cargo_kg', 'capacity_kg', 'capabilities', 'cost', 'source_ids'],
  vehicles: ['vehicle', 'vehicle_kind', 'available', 'capacity_kg', 'capabilities', 'trips_per_vehicle_day', 'cost', 'routes', 'source_ids'],
  funds: ['fund', 'categories', 'commitment', 'released', 'spent', 'remaining', 'release_schedule', 'source_ids'],
  purchases: ['date', 'fund', 'category', 'camp', 'item', 'funded_quantity', 'cost', 'source_ids'],
  slots: ['date', 'camp', 'start', 'end', 'needed', 'staff', 'shortage', 'source_ids'],
  assignments: ['date', 'camp', 'worker', 'role', 'start', 'end', 'hours', 'planning_id', 'source_ids'],
  appointments: ['date', 'camp', 'worker', 'available_from', 'available_until', 'start', 'end', 'hours', 'status', 'source_ids'],
}

const titles = { camps: 'Latest camp allocations', camp_schedule: 'Daily camp occupancy', bedding: 'Bedding and supplies', distributions: 'Camp distribution',
  procurement: 'Supplier quotes and procurement', trips: 'Delivery schedule', vehicles: 'Available vehicles',
  fleet_requirements: 'Trip and vehicle requirements', appointments: 'Doctor availability and assignments',
  route_restrictions: 'Route and access restrictions', medicines: 'Medicine requirements',
  medical_restrictions: 'Medicine handling restrictions', medical_deliveries: 'Medicine deliveries', funds: 'Donor accounts',
  purchases: 'Dated expenses', transfers: 'Transfers', slots: 'Camp staffing by shift', assignments: 'Staff assignments' }

export function Operations({ data }) {
  const [day, chooseDay] = useState('')
  const days = useMemo(() => data ? [...new Set(Object.values(data.tables).flat().map(row => row.date).filter(Boolean))].sort() : [], [data])
  if (!data) return <Panel><Empty title="No relief plan available">Upload a message pack to populate this area.</Empty></Panel>
  return <>
    <div className="section-tools"><Status value={data.status} />
      {days.length > 1 && <label className="filter">Operation date <select value={day} onChange={event => chooseDay(event.target.value)}>
        <option value="">All dates</option>{days.map(date => <option key={date} value={date}>{date}</option>)}
      </select></label>}
    </div>
    <Metrics values={Object.entries(data.summary).map(([key, value]) => ({ key, label: labelFor(key), value }))} />
    {Object.entries(data.tables).map(([name, rows]) => <Panel title={titles[name] || labelFor(name)} key={name}>
      <DataTable rows={rows.filter(row => !day || !row.date || row.date === day)} columns={order[name]} />
    </Panel>)}
    <Panel title="Shortages and follow-up"><DataTable rows={data.shortages?.filter(row => !day || !row.date || row.date === day)} empty="No shortages recorded" /></Panel>
  </>
}
