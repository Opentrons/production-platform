export const BOARD_COLORS = {
  info: '#5ad0f0',
  ok: '#3ee0a0',
  warn: '#f0c14a',
  alert: '#ff6b6b',
  orange: '#ff9a4a',
  violet: '#b08cff',
  muted: '#6f93a4',
} as const

export type BoardTone = 'info' | 'ok' | 'warn' | 'alert' | 'muted'

export type BoardChartSlice = {
  name: string
  value: number
  color: string
}

export type BoardChartSpec =
  | {
    kind: 'donut'
    slices: BoardChartSlice[]
    center?: string
  }
  | {
    kind: 'bars'
    items: BoardChartSlice[]
  }
  | {
    kind: 'columns'
    items: BoardChartSlice[]
  }
  | {
    kind: 'lines'
    labels: string[]
    series: Array<{ name: string; color: string; values: number[]; share: number }>
  }
  | {
    kind: 'gauges'
    items: Array<{ name: string; value: number; color: string }>
  }

export function chartNumber(value: number | null | undefined): number {
  return Number.isFinite(value) ? Number(value) : 0
}

export function clampPercent(value: number | null | undefined): number {
  const next = chartNumber(value)
  return Math.max(0, Math.min(100, next))
}

export function versionBarColor(index: number): string {
  const palette = [
    BOARD_COLORS.info,
    BOARD_COLORS.ok,
    BOARD_COLORS.violet,
    BOARD_COLORS.warn,
    BOARD_COLORS.orange,
  ]
  return palette[index % palette.length]
}
