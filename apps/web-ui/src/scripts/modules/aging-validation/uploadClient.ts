import type { GripperPmiLifetimeUploadResponse, LifetimeUploadJob, LifetimeUploadPayload } from '@/scripts/api'

export interface UploadJobClient {
  startUpload: (payload: LifetimeUploadPayload, key: string) => Promise<{ data: LifetimeUploadJob }>
  getUpload: (id: string) => Promise<{ data: LifetimeUploadJob }>
  retryUpload: (id: string) => Promise<{ data: LifetimeUploadJob }>
}
export interface UploadJobState { jobId?: string; requestKey?: string; writtenRows?: number; totalRows?: number; serverStatus?: LifetimeUploadJob['status']; serverPhase?: LifetimeUploadJob['phase'] }

export async function uploadWithProgress(client: UploadJobClient, payload: LifetimeUploadPayload,
  state: UploadJobState, wait = () => new Promise<void>(resolve => setTimeout(resolve, 1500))): Promise<GripperPmiLifetimeUploadResponse> {
  const reconnecting = !!state.jobId
  let job: LifetimeUploadJob
  try {
    job = state.jobId ? (await client.getUpload(state.jobId)).data : (await client.startUpload(payload, state.requestKey!)).data
  } catch (error: any) {
    if (state.jobId && error?.response?.status === 404) {
      state.jobId = undefined
      job = (await client.startUpload(payload, state.requestKey!)).data
    } else throw error
  }
  state.jobId = job.id
  if (reconnecting && job.status === 'error') job = (await client.retryUpload(job.id)).data
  let networkFailures = 0
  while (true) {
    state.serverStatus = job.status
    state.serverPhase = job.phase
    state.writtenRows = job.rows_written; state.totalRows = job.total_rows
    if (job.status === 'success' && job.result) return { success: true, message: '', data: job.result }
    if (job.status === 'error') throw new Error(job.error)
    await wait()
    try {
      job = (await client.getUpload(job.id)).data
      networkFailures = 0
    } catch (error: any) {
      // Brief browser/proxy interruptions must not create another upload or lose its job ID.
      if (error?.response?.status && ![408, 429, 500, 502, 503, 504].includes(error.response.status)) throw error
      if (++networkFailures >= 5) throw error
    }
  }
}
