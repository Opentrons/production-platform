import { createApiClient } from './http'
export interface AgingScript { id: string; name: string; command: string; description: string; tag: 'general'|'risk'; source: 'builtin'|'custom' }
export interface AgingScriptResult { id?: string; ip: string; name?: string; command?: string; environment?: Record<string,string>; success: boolean; exit_code: number|null; stdout: string; stderr: string; error?: string; timed_out?: boolean; output_truncated?: boolean; duration_ms?: number }
export interface AgingScriptResponse { results: AgingScriptResult[]; total: number; success_count: number; failed_count: number }
const api = createApiClient(180000)
export const agingScriptsApi = {
  list: () => api.get<{ builtin_commands: AgingScript[]; custom_commands: AgingScript[] }>('/production/aging-validation/ot3/scripts'),
  save: (payload: Partial<AgingScript>) => api.post<AgingScript>('/production/aging-validation/ot3/scripts', payload),
  remove: (id: string) => api.delete(`/production/aging-validation/ot3/scripts/${encodeURIComponent(id)}`),
  history: () => api.get<AgingScriptResult[]>('/production/aging-validation/ot3/scripts/history'),
  execute: (payload: { test_type?: 'gripper'|'ot3_pmi'; request_key: string; ips: string[]; command: string; timeout: number; progress?: string }) => api.post<AgingScriptResponse>('/production/aging-validation/ot3/scripts/execute', payload, { timeout: 0 }),
}
