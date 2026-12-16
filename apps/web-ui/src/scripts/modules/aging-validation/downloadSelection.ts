import type { RobotFileEntry } from '@/scripts/api'

function dateKey(name: string): string {
  const run = name.match(/(?:^|[_-])run-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})(?:[^0-9]|$)/)
  if (run) return `20${run.slice(1).join('')}`
  const date = name.match(/(?:^|[^0-9])(20\d{2})[-_./]?(\d{2})[-_./]?(\d{2})(?:[^0-9]|$)/)
  return date ? `${date[1]}${date[2]}${date[3]}000000` : ''
}

export function sortDownloadEntries(entries: RobotFileEntry[]): RobotFileEntry[] {
  return [...entries].sort((a, b) => {
    const dates = dateKey(b.name).localeCompare(dateKey(a.name))
    return dates || (b.modified_at ?? 0) - (a.modified_at ?? 0) || b.path.localeCompare(a.path)
  })
}

export function reconcileDownloadSelection(entries: RobotFileEntry[], previous: string[]): string[] {
  const paths = new Set(entries.map(entry => entry.path))
  const retained = previous.filter(path => paths.has(path))
  return retained.length ? retained : entries.slice(0, 1).map(entry => entry.path)
}
