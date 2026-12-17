import { createApiClient } from './http'

export interface AgingOt3Device {
  ip: string
  name: string
  linked_gripper_sn?: string | null
}
export interface AgingLiveDevice extends AgingOt3Device {
  enabled: boolean; gripper_sn: string | null; identity_confirmed: boolean
  identity_source?: 'log' | 'instruments' | 'manual' | null
  configured_gripper_sn?: string; manual_sn_active?: boolean; manual_sn_pending?: boolean
  association_verified: boolean; session_id: string | null; phase: string | null
  status: 'running' | 'waiting' | 'offline' | 'identity_unknown' | 'error' | 'finished' | 'stopped' | 'conflict' | 'disabled'
  conflict: string | null; current_cycle: number | null; target_cycles: number | null; percent: number | null
  updated_at: number | null; sampled_at: number | null; identity_at: number | null
  finished_at?: number | null; completion_time_source?: 'result' | 'log' | 'observed' | null
  completed_gripper_sn?: string | null
  progress_timeout?: number
  previous_completed_cycles?: number; run_current_cycle?: number | null; run_target_cycles?: number | null
  remaining_seconds: number | null; estimate_at?: number | null; estimate_source: 'observed' | 'baseline' | null
  history: Array<{ at: number; cycle: number }>; recent_logs: string[]; error: string | null
}
export interface AgingLiveSnapshot { devices: AgingLiveDevice[]; server_time: number; log_path: string; poll_seconds: number }
const api = createApiClient(15000)
const base = '/production/aging-validation/ot3/monitor'
export const agingLiveApi = {
  snapshot: () => api.get<AgingLiveSnapshot>(base),
  configure: (device: { ip: string; name: string; enabled: boolean; gripper_sn?: string; session_id?: string | null }) => api.put<AgingLiveSnapshot>(`${base}/devices`, device),
  remove: (ip: string) => api.delete(`${base}/devices/${encodeURIComponent(ip)}`),
  bind: (device: AgingLiveDevice, phase: string) => api.post<AgingLiveSnapshot>(`${base}/devices/${encodeURIComponent(device.ip)}/stage`, { session_id: device.session_id, gripper_sn: device.gripper_sn, phase }),
}
