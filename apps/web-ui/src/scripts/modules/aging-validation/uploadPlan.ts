export const progressOptions = ['1/8 Lifetime', '1/4 Lifetime', '1/2 Lifetime', '1 Lifetime', '2 Lifetime', '3 Lifetime']
export const testTypes = ['life', 'cap', 'force'] as const
export type TestType = typeof testTypes[number]
export interface RunPlan { currentCycles: number; currentDays: number; nextStage: string | null; nextCycles: number | null; nextDays: number | null }
const baseCycles = 19_500
const baseDays = 4.09
const millisecondsPerDay = 86_400_000

function daysFor(cycles: number) { return Number((cycles / baseCycles * baseDays).toFixed(2)) }

export function planFor(progress: string, completedStage?: string): RunPlan {
  const factors = [1, 2, 4, 8, 16, 24]
  const i = progressOptions.indexOf(progress)
  if (i < 0) throw new Error('Invalid lifetime stage')
  const previous = completedStage === undefined ? i - 1 : progressOptions.indexOf(completedStage)
  if (previous >= i || (completedStage && previous < 0)) throw new Error('Invalid completed lifetime stage')
  const currentCycles = (factors[i] - (factors[previous] || 0)) * baseCycles
  const nextCycles = i + 1 < factors.length ? (factors[i + 1] - factors[i]) * baseCycles : null
  return { currentCycles, currentDays: daysFor(currentCycles), nextStage: progressOptions[i + 1] || null, nextCycles, nextDays: nextCycles === null ? null : daysFor(nextCycles) }
}

function parseCalendarTime(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value) || value.startsWith('0000-')) return null
  // Use UTC arithmetic on the Beijing wall-clock fields, independent of the browser's timezone.
  const date = new Date(`${value}:00Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 16) === value ? date : null
}

export function estimateRunEnd(startAt: string, cycles: number | null) {
  const start = parseCalendarTime(startAt)
  if (!start || cycles === null) return null
  const end = new Date(start.getTime() + Math.round(daysFor(cycles) * millisecondsPerDay)).toISOString()
  return end.length === 24 ? end.slice(0, 19).replace('T', ' ') : null
}

export function targetSheet(sn: string, progress: string, type: TestType) { return `${progress.replace(' Lifetime', '')}-${type}-${sn.trim() || 'SN'}` }
export function suggestType(name: string): TestType {
  if (/(?:^|[_ .-])cap(?:[_ .-]|$)/i.test(name)) return 'cap'
  if (/lifetime/i.test(name)) return 'life'
  if (/(?:^|[_ .-])force(?:[_ .-]|$)/i.test(name)) return 'force'
  return 'life'
}
export interface PlanGroup { serialNumber: string; progress: string; nextStartAt: string; files: Array<{ testType: TestType }> }
export type PlanIssue = 'empty' | 'missingSn' | 'invalidSn' | 'missingTime' | 'invalidTime' | 'duplicate'
export function validatePlan(groups: PlanGroup[]): PlanIssue | null {
  const active = groups.filter(g => g.files.length)
  if (!active.length) return 'empty'
  const targets = new Set<string>()
  for (const group of active) {
    if (!group.serialNumber.trim()) return 'missingSn'
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(group.serialNumber.trim())) return 'invalidSn'
    const nextCycles = planFor(group.progress).nextCycles
    if (group.files.some(f => f.testType === 'life') && nextCycles !== null) {
      if (!group.nextStartAt) return 'missingTime'
      if (!estimateRunEnd(group.nextStartAt, nextCycles)) return 'invalidTime'
    }
    for (const file of group.files) {
      const target = targetSheet(group.serialNumber, group.progress, file.testType)
      if (targets.has(target)) return 'duplicate'
      targets.add(target)
    }
  }
  return null
}
