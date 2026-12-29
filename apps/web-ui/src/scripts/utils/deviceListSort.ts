import type { RobotInfo } from '@/scripts/api'

function naturalCompare(left: string, right: string): number {
  return left.localeCompare(right, undefined, { numeric: true, sensitivity: 'base' })
}

export function compareDevicesForList(left: RobotInfo, right: RobotInfo): number {
  const leftHealthy = left.service_status === 'normal' ? 0 : 1
  const rightHealthy = right.service_status === 'normal' ? 0 : 1
  if (leftHealthy !== rightHealthy) return leftHealthy - rightHealthy

  const leftName = left.name?.trim() || ''
  const rightName = right.name?.trim() || ''
  const leftUnnamed = leftName ? 0 : 1
  const rightUnnamed = rightName ? 0 : 1
  if (leftUnnamed !== rightUnnamed) return leftUnnamed - rightUnnamed

  const byName = naturalCompare(leftName || left.ip, rightName || right.ip)
  if (byName) return byName
  return naturalCompare(left.ip, right.ip)
}

export function sortDevicesForList(robots: RobotInfo[]): RobotInfo[] {
  return [...robots].sort(compareDevicesForList)
}
