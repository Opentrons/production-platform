import type { LifetimeDashboardData } from '../../api/lifetimeDashboard'

interface SnapshotStorage {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
  readonly length: number
  key(index: number): string | null
}
const prefix = 'aging-dashboard:v1:'
export function spreadsheetId(source: string): string | null {
  if (/^[A-Za-z0-9_-]{20,}$/.test(source.trim())) return source.trim()
  try {
    const url = new URL(source.trim())
    if (url.protocol !== 'https:' || url.hostname !== 'docs.google.com') return null
    return url.pathname.match(/^\/spreadsheets\/d\/([A-Za-z0-9_-]+)(?:\/.*)?$/)?.[1] || null
  } catch { return null }
}

export function readSnapshot(source: string, account: string, storage: SnapshotStorage = localStorage): LifetimeDashboardData | null {
  const id = spreadsheetId(source)
  if (!id || !account) return null
  const key = `${prefix}${encodeURIComponent(account)}:${id}`
  try {
    const saved = JSON.parse(storage.getItem(key) || 'null')
    if (saved?.version !== 1 || saved.data?.spreadsheet_id !== id || !Array.isArray(saved.data?.devices) || !saved.data?.summary || !Number.isFinite(Date.parse(saved.data?.fetched_at))) return null
    if (!saved.data.devices.every((device: any) => device && typeof device.sn === 'string' && typeof device.sheet_id === 'number' && Array.isArray(device.stages) && Array.isArray(device.pmi) && Array.isArray(device.warnings))) return null
    if (!Array.isArray(saved.data.warnings)) return null
    return { ...saved.data, cached: true, stale: saved.data.stale || Date.now() - Date.parse(saved.data.fetched_at) > (saved.data.cache?.ttl_seconds || 600) * 1000 }
  } catch { return null }
}

export function saveSnapshot(data: LifetimeDashboardData, account: string, storage: SnapshotStorage = localStorage) {
  if (!account || !spreadsheetId(data.spreadsheet_id)) return
  try {
    const accountPrefix = `${prefix}${encodeURIComponent(account)}:`
    const keys = Array.from({ length: storage.length }, (_, i) => storage.key(i)).filter((key): key is string => !!key?.startsWith(accountPrefix))
    const current = `${accountPrefix}${data.spreadsheet_id}`
    for (const key of keys.filter(k => k !== current).slice(0, Math.max(0, keys.length - 3))) storage.removeItem(key)
    storage.setItem(current, JSON.stringify({ version: 1, data }))
  } catch { /* A disabled or full browser cache must not block viewing. */ }
}
