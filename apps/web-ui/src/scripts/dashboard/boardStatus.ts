export type BoardLamp = 'ok' | 'warn' | 'error' | 'pending'

const CONFIG_PATTERN = /not_configured|no_enabled_keys|api[\s_-]?key|token|expired|\u8fc7\u671f|\u672a\u914d\u7f6e|\u5c1a\u672a\u914d\u7f6e|unauthorized|forbidden|\b401\b|\b403\b|credential|permission|\u6743\u9650|github|duro|authentication|not configured/i

export function classifyBoardError(error?: string | null): BoardLamp | null {
  const text = String(error || '').trim()
  if (!text) return null
  return CONFIG_PATTERN.test(text) ? 'error' : 'warn'
}

export function resolveBoardLamp(options: {
  loading?: boolean
  summaryReady?: boolean
  summaryError?: string | null
  error?: string | null
  warn?: boolean
}): BoardLamp {
  if (!options.summaryReady && options.loading) return 'pending'
  if (options.summaryError) return classifyBoardError(options.summaryError) || 'warn'
  const errorLamp = classifyBoardError(options.error)
  if (errorLamp) return errorLamp
  if (options.warn) return 'warn'
  if (!options.summaryReady) return 'pending'
  return 'ok'
}
