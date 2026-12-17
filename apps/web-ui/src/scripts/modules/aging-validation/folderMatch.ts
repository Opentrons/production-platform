import type { TestType } from './uploadPlan'

export interface FileIdentity { serialNumber: string; progress: string; testType: TestType; run: string; batch?: string }
export interface ServerFileRef { relative_path: string; size: number; modified_ns: string }
export interface Ot3FileRef { ip: string; relative_path: string; size: number; modified_at: number }
export interface FolderCandidate {
  id: string; name: string; path: string; size: number; lastModified: number
  file?: File; serverFile?: ServerFileRef; ot3File?: Ot3FileRef; identity: FileIdentity | null
}
export type FolderSource = { id: string; label: string; files: FolderCandidate[] }
  & ({ kind: 'local' | 'server' } | { kind: 'ot3'; ip: string; directory: string })
export interface MatchConfig {
  serialNumber: string; progress: string; batchRun: string; batchPolicy: 'same' | 'latestEach'
  choices: Partial<Record<TestType, string>>
}
export interface MatchSlot { testType: TestType; candidates: FolderCandidate[]; selected: FolderCandidate | null; ambiguous?: boolean }
export function parseFilename(name: string): FileIdentity | null {
  const match = name.match(/^gripper_(lifetime_test|robot_sensor_check|robot_force_check)_run-(\d{2}(?:-\d{2}){5})_(?:(?:force|pwm)_[^_]+_)?SN-([A-Za-z0-9][A-Za-z0-9._-]{2,63}?)(?:_(?:force|pwm)_[^_]+)?_progress-(1_8|1_4|1_2|1|2|3)(?:_batch-([A-Za-z0-9-]{1,32}))?_(life|cap|force)\.csv$/)
  if (!match) return null
  const [, prefix, run, serialNumber, progress, batch, type] = match
  if (({ lifetime_test: 'life', robot_sensor_check: 'cap', robot_force_check: 'force' } as Record<string, string>)[prefix] !== type) return null
  const [year, month, day, hour, minute, second] = run.split('-')
  const iso = `20${year}-${month}-${day}T${hour}:${minute}:${second}`
  const date = new Date(`${iso}Z`)
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 19) !== iso) return null
  return { serialNumber, progress: `${progress.replace('_', '/')} Lifetime`, testType: type as TestType, run, ...(batch ? { batch } : {}) }
}

export function batchKey(identity: FileIdentity) { return identity.batch ? `batch:${identity.batch}` : identity.run }

export function matchDevice(files: FolderCandidate[], config: MatchConfig) {
  const matching = files.filter(f => f.identity?.serialNumber === config.serialNumber.trim() && f.identity.progress === config.progress)
    .sort((a, b) => b.identity!.run.localeCompare(a.identity!.run) || a.path.localeCompare(b.path))
  const runs = [...new Set(matching.map(f => batchKey(f.identity!)))]
  const run = config.batchRun || runs[0] || ''
  const anchor = matching.find(file => file.identity!.testType === 'life') ?? matching[0]
  const preferredBatch = anchor?.identity?.batch
  const slots: MatchSlot[] = (['cap', 'force', 'life'] as TestType[]).map(testType => {
    let candidates = matching.filter(f => f.identity!.testType === testType)
    if (config.batchPolicy === 'same') candidates = candidates.filter(f => batchKey(f.identity!) === run)
    const preferred = config.batchPolicy === 'latestEach' && preferredBatch
      ? candidates.filter(f => f.identity!.batch === preferredBatch) : candidates
    const newest = preferred.filter(f => f.identity!.run === preferred[0]?.identity?.run)
    const chosen = config.choices[testType]
    return { testType, candidates, ambiguous: newest.length > 1,
      selected: chosen ? candidates.find(f => f.id === chosen) || null : newest.length === 1 ? newest[0] : null }
  })
  return { runs, run, slots }
}

export function parseSerialNumbers(text: string) { return [...new Set(text.split(/[\s,;，；]+/).map(s => s.trim()).filter(Boolean))] }
