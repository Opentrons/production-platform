import { createApiClient } from '@/scripts/api/http'

const api = createApiClient(30000)
const base = '/robots/software'

export interface SoftwareImage {
  name: string
  version: string
  channel?: 'release' | 'beta' | string
  source?: 'local' | 'github' | string
  size?: number
  url?: string | null
  label?: string
}

export interface SoftwareRobot {
  ip: string
  name?: string | null
  api_version?: string | null
  service_status?: string
  robot_model?: string | null
  serial_number?: string | null
}

export interface SoftwareUpgradeRobot extends SoftwareRobot {
  status: 'queued' | 'running' | 'success' | 'failed' | 'skipped' | string
  stage?: string
  progress?: number | null
  message?: string
  logs?: string[]
}

export interface SoftwareUpgradeJob {
  id: string
  source: string
  channel: string
  image: string
  version: string
  status: string
  stage?: string
  message?: string
  robots: SoftwareUpgradeRobot[]
  created_at: string
  finished_at?: string | null
}

export interface SoftwareSchedule {
  id: string
  channel: 'release' | 'beta'
  interval: 'daily' | 'weekly'
  enabled: boolean
  robots: SoftwareRobot[]
  last_version?: string | null
  last_run_at?: string | null
  last_job_id?: string | null
  last_error?: string | null
  next_run_at?: string | null
  created_at: string
}

export const softwareManagementApi = {
  catalog: (source: 'local' | 'github', channel: 'release' | 'beta') =>
    api.get<{ images: SoftwareImage[]; latest?: string | null; directory?: string; github_error?: string | null; builds_error?: string | null }>(
      `${base}/catalog`,
      { params: { source, channel }, timeout: 90000 },
    ),
  robots: () => api.get<{ robots: SoftwareRobot[]; count: number }>(`${base}/robots`),
  jobs: () => api.get<{ jobs: SoftwareUpgradeJob[] }>(`${base}/jobs`),
  job: (id: string) => api.get<SoftwareUpgradeJob>(`${base}/jobs/${id}`),
  upgrade: (payload: { ips: string[]; source: 'local' | 'github'; channel: 'release' | 'beta'; image: string; version?: string }) =>
    api.post<SoftwareUpgradeJob>(`${base}/upgrade`, payload),
  schedules: () => api.get<{ schedules: SoftwareSchedule[] }>(`${base}/schedules`),
  createSchedule: (payload: {
    ips: string[]
    channel: 'release' | 'beta'
    interval: 'daily' | 'weekly'
    robots?: Array<{ ip: string; name?: string | null; api_version?: string | null }>
  }) => api.post<SoftwareSchedule>(`${base}/schedules`, payload),
  setScheduleEnabled: (id: string, enabled: boolean) =>
    api.post<SoftwareSchedule>(`${base}/schedules/${id}/enabled`, { enabled }),
  deleteSchedule: (id: string) => api.delete<{ deleted: boolean }>(`${base}/schedules/${id}`),
}
