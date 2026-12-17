import type { AgingLiveDevice, AgingOt3Device } from '../../api/agingLive'
import type { LifetimeDevice } from '../../api/lifetimeDashboard'

export const LIVE_POLL_SECONDS = 30
export const LIVE_LOG_SAMPLE_SECONDS = 3 * 60
export const LIVE_SAMPLE_TTL = 3 * LIVE_LOG_SAMPLE_SECONDS
export const LIVE_IDENTITY_TTL = LIVE_SAMPLE_TTL
export const LIVE_PROGRESS_TTL = LIVE_SAMPLE_TTL

export function ot3DeviceLabel(device: AgingOt3Device) {
  return [device.name === device.ip ? '' : device.name, device.ip, device.linked_gripper_sn].filter(Boolean).join(' · ')
}

export function ageSeconds(timestamp: number | null, now: number) {
  return timestamp === null ? null : Math.max(0, Math.floor(now - timestamp))
}
export function freshLive(device: AgingLiveDevice, now: number) {
  return device.enabled && device.association_verified && device.identity_confirmed &&
    !!device.sampled_at && now - device.sampled_at <= LIVE_SAMPLE_TTL && !!device.identity_at && now - device.identity_at <= LIVE_IDENTITY_TTL && device.status !== 'conflict'
}
export function matchedLive(devices: LifetimeDevice[], live: AgingLiveDevice[], now: number) {
  const matches = new Map<number, AgingLiveDevice>()
  for (const device of devices) {
    if (devices.filter(d => d.sn === device.sn).length !== 1) continue
    const candidates = live.filter(d => d.enabled && d.gripper_sn === device.sn)
    if (candidates.length !== 1) continue
    const candidate = candidates[0]
    if (candidate.linked_gripper_sn !== undefined && candidate.linked_gripper_sn !== device.sn) continue
    if (freshLive(candidate, now)) matches.set(device.sheet_id, candidate)
  }
  return matches
}
export function overlayLive(devices: LifetimeDevice[], live: AgingLiveDevice[], now: number): LifetimeDevice[] {
  const matches = matchedLive(devices, live, now)
  return devices.map(device => {
    const monitored = live.some(d => d.enabled && d.gripper_sn === device.sn)
    if (!monitored) return device
    const state = matches.get(device.sheet_id)
    // Historical measurements and completion counts remain untouched.
    const status = state?.status === 'running' ? 'running' : state?.status === 'error' ? 'failed' : device.status === 'completed' && state?.status === 'finished' ? 'completed' : 'unknown'
    return { ...device, status, current_stage: state?.phase || device.current_stage }
  })
}
