import { ref } from 'vue'
import { progressOptions, type TestType } from './uploadPlan.ts'
import type { GripperPmiLifetimeUploadResponse, LifetimeUploadJob, LifetimeUploadPayload } from '@/scripts/api'
import type { FolderSource, ServerFileRef, Ot3FileRef, MatchSlot } from './folderMatch'
export interface QueueFile {
  id: string; file: File | { name: string; size: number; lastModified: number }; testType: TestType; status: 'queued' | 'uploading' | 'success' | 'error'
  directLife?: boolean; candidateId?: string; relativePath?: string; serverFile?: ServerFileRef; ot3File?: Ot3FileRef; run?: string; batch?: string
  error: string; result: GripperPmiLifetimeUploadResponse['data'] | null
  jobId?: string; requestKey?: string; writtenRows?: number; totalRows?: number
  serverStatus?: 'queued' | 'uploading' | 'success' | 'error'
  serverPhase?: LifetimeUploadJob['phase']
}
export interface DeviceUploadGroup {
  id: string; serialNumber: string; progress: string; mode: string; nextStartAt: string; files: QueueFile[]
  uploadMode?: 'life' | 'matched'; directCandidateId?: string; directType?: TestType;
  batchRun: string; batchPolicy: 'same' | 'latestEach'; choices: Partial<Record<TestType, string>>; allowPartial: boolean
}
let queueSequence = 0
// Also works on an HTTP LAN origin, where crypto.randomUUID is unavailable.
export function queueId() { return `${Date.now().toString(36)}-${++queueSequence}` }
export function makeGroup(): DeviceUploadGroup {
  return { uploadMode: 'life', id: queueId(), serialNumber: '', progress: '1/8 Lifetime', mode: 'Fast', nextStartAt: '', files: [], batchRun: '', batchPolicy: 'latestEach', choices: {}, allowPartial: true }
}
type DeviceSettings = Pick<DeviceUploadGroup, 'serialNumber' | 'progress' | 'mode'>
const settingsKey = (account: string) => `aging-upload-devices:v1:${encodeURIComponent(account)}`
const validDeviceSettings = (value: unknown): value is DeviceSettings => {
  if (!value || typeof value !== 'object') return false
  const settings = value as Partial<DeviceSettings>
  return typeof settings.serialNumber === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(settings.serialNumber)
    && typeof settings.progress === 'string' && progressOptions.includes(settings.progress)
    && (settings.mode === 'Fast' || settings.mode === 'Normal')
}

export function readUploadDevices(account: string, storage?: Pick<Storage, 'getItem'>): DeviceUploadGroup[] {
  if (!account) return []
  try {
    const saved: unknown = JSON.parse((storage ?? localStorage).getItem(settingsKey(account)) ?? '[]')
    return Array.isArray(saved) ? saved.filter(validDeviceSettings).map(settings => ({
      ...makeGroup(), serialNumber: settings.serialNumber, progress: settings.progress, mode: settings.mode,
    })) : []
  } catch { return [] }
}

export function saveUploadDevices(account: string, groups: DeviceUploadGroup[], storage?: Pick<Storage, 'setItem'>) {
  if (!account) return false
  const settings = groups.map(({ serialNumber, progress, mode }) => ({ serialNumber: serialNumber.trim(), progress, mode })).filter(validDeviceSettings)
  try {
    (storage ?? localStorage).setItem(settingsKey(account), JSON.stringify(settings))
    return true
  } catch { return false }
}

function createWorkspace(account: string) {
  const savedDevices = readUploadDevices(account)
  return {
    account,
    groups: ref<DeviceUploadGroup[]>(savedDevices.length ? savedDevices : [makeGroup()]),
    folders: ref<FolderSource[]>([]),
    submitting: ref(false),
    errorMessage: ref(''),
  }
}

// Keep the active account's file selections in memory while switching workspace tabs.
let workspace: ReturnType<typeof createWorkspace> | undefined
export function uploadWorkspace(account: string) {
  if (workspace?.account !== account) workspace = createWorkspace(account)
  return workspace
}

export function reconcileMatches(group: DeviceUploadGroup, slots: MatchSlot[]) {
  const previous = new Map(group.files.map(f => [f.candidateId, f]))
  group.files = slots.flatMap(slot => {
    const candidate = slot.selected
    if (!candidate) return []
    const saved = previous.get(candidate.id)
    if (saved) return [saved]
    return [{ id: queueId(), candidateId: candidate.id,
      file: candidate.file || { name: candidate.name, size: candidate.size, lastModified: candidate.lastModified },
      serverFile: candidate.serverFile, ot3File: candidate.ot3File, relativePath: candidate.path,
      run: candidate.identity!.run, batch: candidate.identity!.batch,
      testType: slot.testType, status: 'queued', error: '', result: null } as QueueFile]
  })
}

export async function sendPendingFiles(
  groups: DeviceUploadGroup[],
  send: (payload: LifetimeUploadPayload, item: QueueFile) => Promise<GripperPmiLifetimeUploadResponse>,
  fallbackError: string,
  ids?: string[],
  dependencyError = fallbackError,
) {
  // Snapshot the batch before waiting for network requests. Successful files are never retried.
  const order = { cap: 0, force: 1, life: 2 }
  const jobs = groups.flatMap(group => group.files.filter(item => item.status !== 'success' && (!ids || ids.includes(item.id))).sort((a, b) => order[a.testType] - order[b.testType]).map(item => ({
    item, payload: { configFile: item.serverFile || item.ot3File ? undefined : item.file as File, serverFile: item.serverFile, ot3File: item.ot3File, serialNumber: group.serialNumber.trim(), testType: item.testType,
      progress: group.progress, mode: group.mode, nextStartAt: group.nextStartAt, ...(item.directLife ? {directLife: true} : {}) },
  })))
  const activeDevices = new Set<string>()
  async function run(item: QueueFile, payload: typeof jobs[number]['payload']) {
    item.status = 'uploading'; item.error = ''
    item.requestKey ||= queueId()
    try {
      const response = await send(payload, item)
      if (!response.success) throw new Error(response.message)
      item.result = response.data; item.status = 'success'
    } catch (error: any) {
      const detail = error?.response?.data?.detail
      item.error = typeof detail === 'string' ? detail : error?.message || fallbackError
      item.status = 'error'
    }
  }
  // Pre-submit at most two device files; the backend serializes Google writes.
  async function worker() {
    while (jobs.length) {
      const index = jobs.findIndex(job => !activeDevices.has(job.payload.serialNumber))
      if (index < 0) return
      const [{ item, payload }] = jobs.splice(index, 1)
      if (item.testType === 'life' && groups.some(g => g.serialNumber.trim() === payload.serialNumber && g.progress === payload.progress && g.files.some(f => f.testType !== 'life' && f.status !== 'success'))) {
        item.error = dependencyError
        continue
      }
      activeDevices.add(payload.serialNumber)
      try { await run(item, payload) } finally { activeDevices.delete(payload.serialNumber) }
    }
  }
  await Promise.all([worker(), worker()])
}
