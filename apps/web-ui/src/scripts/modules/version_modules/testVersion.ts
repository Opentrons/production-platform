interface TestVersionSource {
  test_version?: string | null
  test_commit_id?: string | null
  test_commit_hash?: string | null
}

export function shortCommitId(value?: string | null): string {
  return value?.trim().slice(0, 10) || '—'
}

export function displayTestVersion(entry: TestVersionSource): string {
  const raw = entry.test_version?.trim() || ''
  const embedded = raw.match(/_g([^-]+)(?:-|$)/i)?.[1]
    ?? raw.match(/(?:^|-)([0-9a-f]{7,40})(?=-|$)/i)?.[1]
  const hashes = [entry.test_commit_id, entry.test_commit_hash, embedded, raw]
    .map(value => value?.trim() || '')
    .filter(value => /^[0-9a-f]{7,40}$/i.test(value))
  return shortCommitId(hashes.find(hash => hash.length >= 10) || hashes[0] || embedded || raw)
}
