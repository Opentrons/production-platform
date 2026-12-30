import { createApiClient } from '@/scripts/api/http'

const api = createApiClient(30000)

export interface DashboardUploadProductTrendItem {
  model: string
  total: number
  share: number
  daily_count: number[]
  daily_share: number[]
}

export interface DashboardUploadProductTrend {
  start_date: string | null
  end_date: string
  days: string[]
  daily_total: number[]
  products: DashboardUploadProductTrendItem[]
  error?: string | null
}

export interface DashboardUploadSummary {
  total: number
  success: number
  failed: number
  running: number
  success_rate: number
  today_total: number
  today_success: number
  today_failed: number
  today_success_rate: number
  product_trend?: DashboardUploadProductTrend
  error?: string | null
}

export interface DashboardDeviceSummary {
  total: number
  online: number
  offline: number
  abnormal: number
  refreshing?: boolean
  cached_at?: string | null
  error?: string | null
}

export interface DashboardSoftwareSummary {
  online: number
  versions: Array<{ version: string; count: number }>
  active_jobs: number
  failed_jobs: number
  enabled_schedules: number
  error?: string | null
}

export interface DashboardBomSummary {
  records: number
  checks: number
  passed: number
  failed: number
  pending: number
  na: number
  alerts: number
  error?: string | null
}

export interface DashboardTestVersionSummary {
  products_scanned: number
  matched_products: number
  parent_menus: number
  components: number
  comparison_enabled: number
  comparison_disabled: number
  updated: number
  missing_commit: number
  cached?: boolean
  error?: string | null
}

export interface DashboardBridgeTokenSummary {
  configured: boolean
  linked: boolean
  live: boolean
  remaining: number
  quota: number
  used: number
  today_used: number
  refreshed_at: string | null
  error?: string | null
}

export interface DashboardEngineeringSummary {
  scan_count: number
  total_alerts: number
  pending_alerts: number
  last_scanned_at?: string | null
  error?: string | null
}

export interface DashboardSystemHealthFunction {
  id: string
  health: 'ok' | 'warn' | 'error' | string
  elapsed_ms: number
  weight: number
  resource_units: number
  resource_share: number
  error?: string | null
}

export interface DashboardSystemHealthSummary {
  status: 'ok' | 'warn' | 'error' | string
  healthy: number
  total: number
  cpu_percent: number
  memory_mb: number
  memory_percent: number
  checked_at?: string | null
  functions: DashboardSystemHealthFunction[]
  error?: string | null
}

export interface DashboardSystemRiskFactor {
  id: string
  score: number
  level: 'L' | 'M' | 'H' | 'C' | string
  value: string
}

export interface DashboardSystemRiskLevel {
  id: 'L' | 'M' | 'H' | 'C' | string
  count: number
  share: number
}

export interface DashboardSystemRiskSummary {
  status: 'ok' | 'warn' | 'error' | string
  overall: number
  level: 'L' | 'M' | 'H' | 'C' | string
  cpu_percent: number
  memory_percent: number
  disk_percent: number
  latency_ms: number
  checked_at?: string | null
  levels: DashboardSystemRiskLevel[]
  factors: DashboardSystemRiskFactor[]
  error?: string | null
}

export interface DashboardSummary {
  generated_at: string
  modules: string[]
  system_health?: DashboardSystemHealthSummary
  system_risk?: DashboardSystemRiskSummary
  uploads?: DashboardUploadSummary
  devices?: DashboardDeviceSummary
  software?: DashboardSoftwareSummary
  bom?: DashboardBomSummary
  test_versions?: DashboardTestVersionSummary
  bridge_tokens?: DashboardBridgeTokenSummary
  engineering?: DashboardEngineeringSummary
}

export const dashboardApi = {
  summary: () => api.get<DashboardSummary>('/dashboard/summary'),
}
