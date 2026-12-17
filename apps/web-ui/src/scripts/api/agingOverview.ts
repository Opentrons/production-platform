import { createApiClient } from './http'

export type OverviewKind = 'gripper' | 'ot3' | 'pipette'
export type OverviewStatus = 'running' | 'waiting' | 'offline' | 'identity_unknown' | 'error' | 'finished' | 'stopped' | 'conflict' | 'disabled' | 'idle'
export interface OverviewTest {
  test_key: string
  session_id: string | null
  phase: string | null
  mode: string | null
  status: OverviewStatus
  current_cycle: number | null
  target_cycles: number | null
  previous_completed_cycles?: number
  run_current_cycle?: number | null
  run_target_cycles?: number | null
  percent: number | null
  sampled_at: number | null
  progress_at: number | null
  stale: boolean
  progress_timeout: number
  identity_expires_at: number | null
  estimated_end: number | null
  estimate_source: 'fixed' | 'progress' | 'observed' | 'baseline' | null
  estimate_while_waiting: boolean
  finished_at: number | null
  progress_detail?: string | null
  log_path?: string | null
  error?: string | null
  completion_time_source?: 'result' | 'log' | 'observed' | null
}
export interface OverviewDevice {
  device_key: string
  device_type: OverviewKind
  name: string
  ip: string
  sn: string | null
  detail_route: 'GripperDevices' | 'Ot3PmiOverview' | null
  tests: OverviewTest[]
}
export interface OverviewSource { available: boolean; sampled_at: number | null; error: string | null }
export interface AgingOverview {
  server_time: number
  poll_seconds: number
  sample_ttl: number
  sources: Record<OverviewKind, OverviewSource>
  devices: OverviewDevice[]
}
const api = createApiClient(15000)
export const agingOverviewApi = {
  snapshot: () => api.get<AgingOverview>('/production/aging-validation/overview'),
}
