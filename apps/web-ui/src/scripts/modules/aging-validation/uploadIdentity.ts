import { makeGroup, type DeviceUploadGroup } from './uploadQueue.ts'
import type { AgingOt3Device } from '../../api/agingLive'

export function linkedUploadSn(device: AgingOt3Device | undefined) {
  const sn = device?.linked_gripper_sn?.trim() || ''
  return /^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(sn) && !['unknown', 'none', 'null', 'undefined'].includes(sn.toLowerCase()) ? sn : ''
}

export function selectOt3UploadGroup(groups: DeviceUploadGroup[], sn: string) {
  const existing = groups.find(group => group.serialNumber.trim() === sn)
  if (existing) return existing
  // Reuse an idle card, never retarget files selected for another robot.
  const idle = groups.find(group => !group.serialNumber.trim() && !group.files.length)
    ?? (groups.length === 1 && !groups[0].files.length ? groups[0] : undefined)
  const group = idle ?? makeGroup()
  group.serialNumber = sn
  group.batchRun = ''
  group.choices = {}
  if (!idle) groups.push(group)
  return group
}
