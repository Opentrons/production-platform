import type { LifetimeDevice } from '../../api/lifetimeDashboard'

export const chartStates = ['completed', 'running', 'pending', 'failed', 'unknown'] as const
export type ChartState = typeof chartStates[number]
export type TrendMetric = 'cycles' | 'force' | 'jaw' | 'cap'
export const stateColors: Record<ChartState, string> = {
  completed: '#23876b', running: '#3789bd', pending: '#dce5e9', failed: '#d16a59', unknown: '#a18abb',
}
export function normalizeState(value: string): ChartState {
  return chartStates.includes(value as ChartState) ? value as ChartState : 'unknown'
}
export function statusCounts(devices: LifetimeDevice[]) {
  const counts = { completed: 0, running: 0, pending: 0, failed: 0, unknown: 0 }
  devices.forEach(device => counts[normalizeState(device.status)]++)
  return counts
}
export function stageCounts(device: LifetimeDevice) {
  const counts = { completed: 0, running: 0, pending: 0, failed: 0, unknown: 0 }
  device.stages.forEach(stage => counts[normalizeState(stage.status_key)]++)
  return counts
}
function numeric(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}
function fraction(stage: string): number | null {
  const match = stage.trim().match(/^(\d+)(?:\/(\d+))?\s*(?:lifetime|\u5bff\u547d)$/i)
  return match && Number(match[2] || 1) > 0 ? Number(match[1]) / Number(match[2] || 1) : null
}
export function orderedStages(names: string[]) {
  const unique = new Map<string | number, string>()
  names.forEach(name => { if (!unique.has(stageIdentity(name))) unique.set(stageIdentity(name), name) })
  return [...unique.values()].sort((a, b) => {
    const left = fraction(a), right = fraction(b)
    return left !== null && right !== null ? left - right : left !== null ? -1 : right !== null ? 1 : a.localeCompare(b)
  })
}
export function stageIdentity(name: string) {
  return fraction(name) ?? name.trim().toLowerCase()
}
export function deviceTrend(device: LifetimeDevice, metric: TrendMetric) {
  const isPmi = metric === 'force' || metric === 'cap'
  const rows = isPmi ? device.pmi : device.stages
  const stages = orderedStages([...device.stages.map(s => s.stage), ...device.pmi.map(s => String(s.stage || '')).filter(Boolean)])
  // Match equivalent labels such as "1/4 Lifetime" and "1/4 lifetime".
  const sameStage = (a: string, b: string) => stageIdentity(a) === stageIdentity(b)
  const uniqueStages = stages
  const keys = metric === 'cycles' ? ['cycles', 'planned_cycles'] : metric === 'force' ? ['input_force', 'force'] : metric === 'jaw' ? ['jaw_avg', 'jaw_max'] : ['s0_air', 's0_slot', 's1_air', 's1_slot']
  const series = keys.map(key => ({ key, values: uniqueStages.map(stage => {
    const matches = rows.filter(row => sameStage(String(row.stage || ''), stage))
    // A duplicate measurement must not silently turn into a sum or an arbitrary value.
    if (matches.length !== 1) return null
    return numeric((matches[0] as unknown as Record<string, unknown>)[key])
  }) }))
  const measured = series.filter(s => s.key !== 'planned_cycles')
  return { stages: uniqueStages, series, hasData: measured.some(s => s.values.some(value => value !== null)),
    ambiguousStages: uniqueStages.filter(stage => rows.filter(row => sameStage(String(row.stage || ''), stage)).length > 1).length,
    measuredStages: uniqueStages.filter((_, i) => measured.some(s => s.values[i] !== null)).length }
}
