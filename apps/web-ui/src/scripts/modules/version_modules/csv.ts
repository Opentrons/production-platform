export function buildVersionCsv(rows: unknown[][]): string {
  return '\uFEFF' + rows.map(row => row.map(value => {
    const text = String(value ?? '')
    const safe = /^[=+\-@\t\r\n]/.test(text) ? `'${text}` : text
    return `"${safe.replace(/"/g, '""')}"`
  }).join(',')).join('\r\n')
}
