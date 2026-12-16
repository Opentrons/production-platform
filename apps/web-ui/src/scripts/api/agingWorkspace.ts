import { createApiClient } from "./http";
const api = createApiClient(180000);
const base = "/production/aging-validation/workspace";
export type TestKind = "gripper" | "ot3_pmi";
export interface Operation {
  id: string;
  kind: TestKind;
  reason?: string;
  action?: string;
  active?: boolean;
  acknowledged?: boolean;
  created?: number;
  updated?: number;
  at?: number;
  payload: Record<string, any>;
}
export interface Operations {
  alerts: Operation[];
  batches: Operation[];
  events: Operation[];
}
export const workspaceApi = {
  config: (kind: TestKind) =>
    api.get<{ source: string }>(`${base}/config/${kind}`),
  saveConfig: (kind: TestKind, source: string) =>
    api.put(`${base}/config/${kind}`, { source }),
  operations: (kind?: TestKind) =>
    api.get<Operations>(`${base}/operations`, { params: { kind } }),
  acknowledge: (id: string) =>
    api.post(`${base}/alerts/${encodeURIComponent(id)}/acknowledge`),
};
