import { createApiClient } from '@/scripts/api/http'

const client = createApiClient(10000)
export const profiles = {
  z_leveling_test: 'Z Stage',
  ch8_leveling_test: '8CH Pipette',
  ch96_leveling_test: '96CH Pipette',
  gripper_leveling_test: 'Gripper',
}
export type Profile = keyof typeof profiles
export type Status = 'queued' | 'running' | 'waiting_adjustment' | 'paused' | 'cancelling' | 'cancelled' | 'succeeded' | 'failed'
export const active = (status?: string) => ['queued', 'running', 'waiting_adjustment', 'paused', 'cancelling'].includes(status ?? '')

export interface Controller {
  ip: string
  device_id: string
  config_code?: string | null
  alias?: string | null
  model: string
  firmware: string
  configured: boolean
  simulated: boolean
  capabilities: string[]
  job_status: Status | 'idle'
  job_id?: string
}

export interface Parameters {
  test: Profile
  robot_ip: string
  robot_sn: string
  operator_name: string
  max_attempts: number
}

interface Measurement {
  mount: string
  point: string
  direction: string
  attempts: number
  difference: number
  tolerance: number
  pass: boolean
  adjusted_values: number[]
}

export interface Job {
  job_id: string
  status: Status
  point_index?: number
  total_points?: number
  attempt?: number
  error?: string
  result?: Parameters & {
    passed?: boolean
    logs?: string[]
    measurements?: Measurement[]
    adjustment_diff_mm?: number
  }
}

export interface HistoryItem extends Parameters {
  id: string
  job_id: string
  status: Status
  active: boolean
  started_at: string
  finished_at?: string
  alias?: string
  config_code?: string
  ip: string
  simulated: boolean
  passed?: boolean
  measured: number
  total_points: number
  error?: string
}

export interface HistoryDetail extends HistoryItem {
  result?: Job['result']
  has_original: boolean
  has_summary: boolean
  completed_sections: Profile[]
  upload_ready: boolean
  drive_url?: string
}

export const parallelism = {
  async history(page: number, running: boolean) {
    return (await client.get<{ items: HistoryItem[], total: number }>('/parallelism/history', { params: { page, running } })).data
  },
  async detail(id: string) {
    return (await client.get<HistoryDetail>(`/parallelism/history/${encodeURIComponent(id)}`)).data
  },
  async download(id: string, original: boolean) {
    const response = await client.get<Blob>(`/parallelism/history/${encodeURIComponent(id)}/csv`, {
      params: { original }, responseType: 'blob',
    })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(response.data)
    const name = response.headers['content-disposition']?.split("UTF-8''")[1]
    link.download = name ? decodeURIComponent(name) : 'leveling-report.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  },
  async upload(id: string) {
    return (await client.post<{ drive_url: string }>(`/parallelism/history/${encodeURIComponent(id)}/drive`, null,
      { timeout: 180000 })).data
  },
  async devices() {
    return (await client.get<Controller[]>('/parallelism/devices')).data
  },
  async rename(device_id: string, alias: string) {
    return (await client.put<{ alias: string | null }>('/parallelism/devices/alias', { device_id, alias })).data
  },
  async start(controller: Controller, params: Parameters) {
    const { ip, device_id, simulated, config_code } = controller
    return (await client.post<Job>(`/parallelism/${ip}/jobs`, { ...params, device_id, simulated, config_code })).data
  },
  async job(ip: string, id: string, action?: 'cancel' | 'confirm' | 'pause' | 'resume') {
    const path = `/parallelism/${ip}/jobs/${encodeURIComponent(id)}`
    return (action ? await client.post<Job>(`${path}/${action}`) : await client.get<Job>(path)).data
  },
}
