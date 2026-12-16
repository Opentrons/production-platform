import { createApiClient } from './http'
export interface LifetimeStage {
  stage: string; status: string; status_key: string; sn: string; mode: string
  cycles: number | null; hours: number | null; stalls: number | null
  jaw_avg: number | null; jaw_max: number | null; start: string; end: string
  planned_cycles: number; planned_days: number; estimated_end: string | null
}
export interface LifetimeDevice {
  sn: string; title: string; sheet_id: number; url: string; stages: LifetimeStage[]
  pmi: Array<Record<string, string | number | null>>; warnings: string[]
  completed_stages: number; stage_count: number; stage_percent: number
  cycle_percent: number | null; cycles: number | null; hours: number | null
  stalls: number | null; status: string; current_stage: string; mode: string
  jaw_avg: number | null; jaw_max: number | null
}
export interface LifetimeDashboardData {
  title: string; spreadsheet_id: string; url: string; modified_at: string | null
  fetched_at: string; cached: boolean; devices: LifetimeDevice[]; warnings: string[]
  stale?: boolean; cache_error?: string | null
  cache?: { ttl_seconds: number; age_seconds: number; refreshing: boolean; invalidated: boolean }
  summary: { devices: number; running: number; completed: number; cycles: number | null; hours: number | null; stalls: number | null }
}
const api = createApiClient(180000)
export const loadLifetimeDashboard = (source: string, refresh = false) => api.get<LifetimeDashboardData>(
  '/production/aging-validation/gripper-pmi-lifetime/dashboard', { params: { source, refresh } },
)
