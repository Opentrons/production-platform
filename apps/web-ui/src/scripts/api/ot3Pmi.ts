import { createApiClient } from "./http";

export const OT3_PMI_SOURCE =
  "https://docs.google.com/spreadsheets/d/1m4gayVGNkgkgxr_zf_SZHt575BXAuNctoatiJiBzvRE/edit?gid=1000";
export type PmiMode = "low_throughput" | "high_throughput_1000";
export interface PmiRun {
  stage: string;
  mode: PmiMode;
  sn: string;
  status: string;
  cycles: number | null;
  hours: number | null;
  stalls: number | null;
  source_sheet: string;
  source_sheet_id: number | null;
  start: string;
  end: string;
  mean: (number | null)[];
  max_abs: (number | null)[];
  stddev: (number | null)[];
  xy_threshold: number | null;
  z_threshold: number | null;
  precision: string | null;
  has_data: boolean;
}
export interface PmiDevice {
  sheet_id: number;
  name: string;
  url: string;
  runs: PmiRun[];
  completed_tasks: number;
  total_tasks: number;
  percent: number;
  cycles: number;
  hours: number;
  stalls: number;
  status: string;
  current_stage: string | null;
  current_mode: PmiMode | null;
  precision: string | null;
  measured_tasks: number;
  warnings: string[];
}
export interface PmiDashboard {
  spreadsheet_id: string;
  title: string;
  url: string;
  fetched_at: string;
  modified_at: string | null;
  devices: PmiDevice[];
  stages: string[];
  modes: PmiMode[];
  warnings: string[];
  cached: boolean;
  stale?: boolean;
  cache_error?: string;
  cache?: { refreshing: boolean };
  summary: {
    devices: number;
    running: number;
    completed_tasks: number;
    total_tasks: number;
    cycles: number;
    hours: number;
    stalls: number;
  };
}
export interface PmiTrendPoint {
  cycle: number;
  row: number;
  stalls: number | null;
  values: (number | null)[];
}
export interface PmiTrend {
  stage: string;
  series: {
    mode: PmiMode;
    count: number;
    points: PmiTrendPoint[];
    anomalies?: PmiTrendPoint[];
    anomaly_count?: number;
    thresholds?: (number | null)[];
    segments: { segment: number; values: (number | null)[] }[];
  }[];
}
export interface PmiChannel {
  session_id: string | null;
  mode: PmiMode;
  log_path: string;
  status: string;
  phase: string | null;
  current_cycle: number | null;
  target_cycles: number | null;
  percent: number | null;
  updated_at: number | null;
  sampled_at: number | null;
  log_modified_at: number | null;
  progress_timeout?: number;
  started_at?: number | null;
  finished_at?: number | null;
  completion_time_source?: 'result' | 'log' | 'observed' | null;
  remaining_seconds: number | null;
  estimated_end: number | null;
  estimate_source?: 'observed' | 'fixed' | 'progress' | null;
  error: string | null;
  history: { at: number; cycle: number }[];
  recent_logs: string[];
}
export interface PmiMachine {
  ip: string;
  name: string;
  enabled: boolean;
  report_sheet: string;
  spreadsheet_id: string;
  association_conflict: boolean;
  channels: PmiChannel[];
}
export interface PmiSnapshot {
  devices: PmiMachine[];
  server_time: number;
  poll_seconds: number;
}
export interface PmiAutoPolicy {
  ip: string;
  enabled: boolean;
  source: string;
  device: string;
  since: number;
  error: string;
}
export interface PmiAutoTask {
  id: string;
  ip: string;
  run_id: string;
  state: string;
  updated: number;
  payload: {
    source: string;
    error: string;
    run_schedule?: { stage: string; mode: PmiMode; start: string; end: string };
    run_dates_saved?: boolean;
    manifest: {
      state: string;
      device: string;
      phase: string;
      mode: PmiMode;
      completed_cycles: number;
      target_cycles: number;
    };
  };
}
export interface PmiAutoSnapshot {
  policies: PmiAutoPolicy[];
  tasks: PmiAutoTask[];
}
const api = createApiClient(180000);
const monitorApi = createApiClient(15000);
const base = "/production/aging-validation/ot3-pmi";
export const pmiApi = {
  uploadTargets: (source: string) => api.get<{spreadsheet_id: string; url: string; stages: string[]; devices: {name: string; sheet_id: number; targets: {stage: string; mode: string; title: string; sheet_id: number}[]}[]}>(`${base}/uploads/targets`, {params: {source}}),
  upload: (form: FormData) => api.post(`${base}/uploads`, form),
  remoteUpload: (body: Record<string, unknown>) => api.post(`${base}/uploads/remote`, body),
  launch: (body: {
    request_key: string;
    ips: string[];
    mode: PmiMode;
    phase: string;
    cycles: number;
    automatic: boolean;
  }) => api.post<PmiAutoSnapshot>(`${base}/automation/launch`, body),
  endAutomatic: (id: string) =>
    api.post<PmiAutoSnapshot>(
      `${base}/automation/tasks/${encodeURIComponent(id)}/end`,
    ),
  automatic: () => api.get<PmiAutoSnapshot>(`${base}/automation`),
  retryAutomatic: (id: string) =>
    api.post<PmiAutoSnapshot>(
      `${base}/automation/tasks/${encodeURIComponent(id)}/retry`,
    ),
  files: (ip: string) =>
    api.get<{ path: string; size: number; modified_at: number }[]>(
      `${base}/files`,
      { params: { ip } },
    ),
  review: (form: FormData) => api.post<any>(`${base}/uploads/review`, form),
  remoteReview: (body: Record<string, any>) =>
    api.post<any>(`${base}/uploads/remote-review`, body),
  uploads: () => api.get<any[]>(`${base}/uploads`),
  commit: (id: string) =>
    api.post(`${base}/uploads/${encodeURIComponent(id)}/commit`),
  dashboard: (source: string, refresh = false) =>
    api.get<PmiDashboard>(`${base}/dashboard`, { params: { source, refresh } }),
  trend: (source: string, sheet_id: number, stage: string) =>
    api.get<PmiTrend>(`${base}/trend`, { params: { source, sheet_id, stage } }),
  snapshot: () => monitorApi.get<PmiSnapshot>(`${base}/monitor`),
  configure: (
    machine: Pick<
      PmiMachine,
      "ip" | "name" | "enabled" | "report_sheet" | "spreadsheet_id"
    >,
  ) => monitorApi.put<PmiSnapshot>(`${base}/monitor/devices`, machine),
  remove: (ip: string) =>
    monitorApi.delete<PmiSnapshot>(
      `${base}/monitor/devices/${encodeURIComponent(ip)}`,
    ),
  bind: (ip: string, channel: PmiChannel, phase: string) =>
    monitorApi.post<PmiSnapshot>(
      `${base}/monitor/devices/${encodeURIComponent(ip)}/stage`,
      { mode: channel.mode, session_id: channel.session_id, phase },
    ),
};
