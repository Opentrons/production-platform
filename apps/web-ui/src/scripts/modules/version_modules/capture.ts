import { ElMessageBox } from 'element-plus'
import { i18n } from '@/i18n'
import { robotApi, type RobotVersionCaptureResponse } from '@/scripts/api'

export async function withSshFallback<Result>(
  ip: string,
  query: (useSsh: boolean) => Promise<Result>,
): Promise<Result | null> {
  try {
    return await query(false)
  } catch (error: any) {
    if (error.response?.data?.detail?.code !== 'robot_http_unavailable') throw error
  }
  const { t } = i18n.global
  try {
    await ElMessageBox.confirm(
      t('versions.testVersions.sshFallbackMessage', { ip }),
      t('versions.testVersions.sshFallbackTitle'),
      {
        type: 'warning',
        confirmButtonText: t('versions.testVersions.queryViaSsh'),
        cancelButtonText: t('common.actions.cancel'),
        closeOnClickModal: false,
      },
    )
  } catch (reason) {
    if (reason === 'cancel' || reason === 'close') return null
    throw reason
  }
  return query(true)
}

export async function captureWithBarcode(
  payload: Parameters<typeof robotApi.captureVersion>[0],
): Promise<RobotVersionCaptureResponse | null> {
  const response = await withSshFallback(payload.ip, useSsh =>
    robotApi.captureVersion(useSsh ? { ...payload, use_ssh: true } : payload))
  if (!response) return null
  const { data } = response
  if (!('requires_barcode' in data)) return data

  const { t } = i18n.global
  const isZStage = data.barcode_reason === 'z_stage'
  const title = isZStage ? t('versions.testVersions.enterRobotBarcode') : t('versions.testVersions.enterBarcode')
  let previous = ''
  let message = isZStage
    ? t('versions.testVersions.zStageBarcode', { test: payload.test_name })
    : t('versions.testVersions.barcodeMissing', { ip: payload.ip, test: payload.test_name })
  while (true) {
    try {
      const result = await ElMessageBox.prompt(message, title, {
        inputValue: previous,
        inputPlaceholder: isZStage ? 'Robot SN' : t('versions.testVersions.barcode'),
        inputValidator: (value: string) => {
          const barcode = (value || '').trim()
          return (/^[a-z0-9][a-z0-9._-]{0,127}$/i.test(barcode) && !/^(na|none|null|unknown|undefined)$/i.test(barcode))
            || t('versions.testVersions.invalidBarcode')
        },
        closeOnClickModal: false,
        confirmButtonText: t('common.actions.save'),
        cancelButtonText: t('common.actions.cancel'),
      })
      previous = result.value.trim()
    } catch (reason) {
      if (reason === 'cancel' || reason === 'close') return null
      throw reason
    }
    try {
      return (await robotApi.completeVersionBarcode(data.capture_id, previous)).data
    } catch (error: any) {
      if (error.response?.status !== 400) throw error
      message = error.response.data?.detail?.message || t('versions.testVersions.invalidBarcode')
    }
  }
}
