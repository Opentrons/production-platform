import type { AgingOverview, OverviewTest } from '../../api/agingOverview'

const beijingWeekday = new Intl.DateTimeFormat('en-US', { timeZone: 'Asia/Shanghai', weekday: 'short' })

export function endsWithin24Hours(end: number | null | undefined, now: number): boolean {
  if (end == null || !Number.isFinite(end) || !Number.isFinite(now)) return false
  const remaining = end - now
  return remaining > 0 && remaining < 24 * 60 * 60
}

export function weekendDay(timestamp: number | null | undefined): 'saturday' | 'sunday' | null {
  if (timestamp == null || !Number.isFinite(timestamp)) return null
  const date = new Date(timestamp * 1000)
  if (Number.isNaN(date.getTime())) return null
  const day = beijingWeekday.format(date)
  return day === 'Sat' ? 'saturday' : day === 'Sun' ? 'sunday' : null
}

export function mergeOverview(previous: AgingOverview | null, next: AgingOverview): AgingOverview {
  // Keep only the failed family's last response. A successful empty response is
  // authoritative: removed devices must disappear rather than be resurrected.
  const retained = previous?.devices.filter(d => next.sources[d.device_type]?.available === false) ?? []
  return { ...next, devices: [...next.devices, ...retained] }
}

export function currentTest(test: OverviewTest, now: number, sampleTtl = 3 * 180): OverviewTest {
  const stale = test.stale || !test.sampled_at || now - test.sampled_at > sampleTtl
  let status = test.status
  if (!['disabled', 'conflict'].includes(status)) {
    if (stale) status = 'offline'
    else if (['running', 'waiting'].includes(status) && test.identity_expires_at != null && now > test.identity_expires_at) status = 'identity_unknown'
    else if (status === 'running' && test.progress_at != null && now - test.progress_at > test.progress_timeout) status = 'waiting'
  }
  const canEstimate = status === 'running' || (status === 'waiting' && test.estimate_while_waiting)
    || (status === 'offline' && ['running', 'waiting', 'offline'].includes(test.status) && test.finished_at == null)
  return { ...test, status, stale, estimated_end: canEstimate ? test.estimated_end : null }
}

export function remainingParts(end: number, now: number) {
  const minutes = Math.max(1, Math.ceil((end - now) / 60))
  return { days: Math.floor(minutes / 1440), hours: Math.floor(minutes % 1440 / 60), minutes: minutes % 60 }
}
