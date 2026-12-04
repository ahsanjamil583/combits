import { Activity, Banknote, ClipboardCheck, ClipboardList, FileDown, FileText, HeartPulse,
  LayoutDashboard, ScrollText, Soup, Tent, Truck, UsersRound } from 'lucide-react'

export const groups = [
  { label: 'Overview', items: [
    { id: 'overview', label: 'Dashboard', icon: LayoutDashboard },
    { id: 'messages', label: 'Message Center', icon: FileText },
  ] },
  { label: 'Operations', items: [
    { id: 'shelter', label: 'Shelter Planning', icon: Tent },
    { id: 'food', label: 'Food Distribution', icon: Soup },
    { id: 'transport', label: 'Transport', icon: Truck },
    { id: 'medical', label: 'Medical Services', icon: HeartPulse },
    { id: 'budget', label: 'Budget and Funds', icon: Banknote },
    { id: 'shifts', label: 'Volunteer Shifts', icon: UsersRound },
  ] },
  { label: 'System', items: [
    { id: 'trace', label: 'Execution Trace', icon: ScrollText },
    { id: 'validation', label: 'Validation Center', icon: ClipboardCheck },
    { id: 'updates', label: 'Update History', icon: ClipboardList },
    { id: 'exports', label: 'Export Reports', icon: FileDown },
  ] },
]

export const pages = Object.fromEntries(groups.flatMap(group => group.items.map(item => [item.id, { ...item, group: group.label }])))
export const brandIcon = Activity
