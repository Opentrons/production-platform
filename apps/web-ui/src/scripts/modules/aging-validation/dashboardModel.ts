import type { LifetimeDevice } from '../../api/lifetimeDashboard'

export type DeviceFilter = 'all' | 'running' | 'completed' | 'pending' | 'failed' | 'unknown' | 'attention'
export type DeviceSort = 'attention' | 'sn' | 'progress'
export function needsAttention(device: LifetimeDevice) {
  return device.status === 'failed' || device.status === 'unknown' || device.warnings.length > 0 || (device.stalls ?? 0) > 0
}
export function filterDevices(devices: LifetimeDevice[], search: string, filter: DeviceFilter, sort: DeviceSort) {
  const query = search.trim().toLowerCase()
  return devices.filter(d => d.sn.toLowerCase().includes(query) && (filter === 'all' || (filter === 'attention' ? needsAttention(d) : d.status === filter))).sort((a, b) => {
    if (sort === 'attention') {
      const priority = (d: LifetimeDevice) => (needsAttention(d) ? 10 : 0) + (d.status === 'running' ? 2 : 0)
      const delta = priority(b) - priority(a)
      if (delta) return delta
    }
    if (sort === 'progress' && a.stage_percent !== b.stage_percent) return a.stage_percent - b.stage_percent
    return a.sn.localeCompare(b.sn, 'en', { numeric: true })
  })
}
