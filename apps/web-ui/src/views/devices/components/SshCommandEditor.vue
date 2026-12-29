<template>
  <el-dialog
    v-model="sshCommandDialogVisible"
    :title="t(editingSshCommandId ? 'devices.workbench.command.editCustom' : 'devices.workbench.command.addCustom')"
    width="min(620px, calc(100vw - 32px))"
    append-to-body
    :close-on-click-modal="false"
    destroy-on-close
  >
    <div class="ssh-command-dialog-form">
      <label class="command-field">
        <span>{{ t('devices.workbench.command.commandName') }}</span>
        <el-input v-model="sshCommandForm.name" maxlength="80" show-word-limit :placeholder="t('devices.workbench.command.namePlaceholder')" />
      </label>
      <label class="command-field">
        <span>{{ t('devices.workbench.command.commandProperty') }}</span>
        <el-select v-model="sshCommandForm.tag">
          <el-option :label="t('devices.workbench.command.general')" value="general" />
          <el-option :label="t('devices.workbench.command.risk')" value="risk" />
        </el-select>
      </label>
      <label class="command-field">
        <span class="command-field-title">
          {{ t('devices.workbench.command.content') }}
          <small>{{ t('devices.workbench.command.contentHint') }}</small>
        </span>
        <el-input v-model="sshCommandForm.command" type="textarea" :rows="8" maxlength="20000" show-word-limit />
      </label>
      <label class="command-field">
        <span>{{ t('devices.workbench.command.description') }}</span>
        <el-input v-model="sshCommandForm.description" type="textarea" :rows="3" maxlength="500" show-word-limit />
      </label>
    </div>
    <template #footer>
      <el-button @click="sshCommandDialogVisible = false">{{ t('common.actions.cancel') }}</el-button>
      <el-button type="primary" :loading="sshCommandSaving" @click="saveSshCommand">{{ t('common.actions.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { robotApi, type RobotSshCommand } from '@/scripts/api'

const { t } = useI18n()
const emit = defineEmits<{ saved: [command: RobotSshCommand]; deleted: [id: string] }>()
const sshCommandDialogVisible = ref(false)
const sshCommandSaving = ref(false)
const editingSshCommandId = ref('')
const sshCommandForm = ref({
  name: '',
  command: '',
  description: '',
  tag: 'general' as RobotSshCommand['tag']
})

function normalizeError(error: any) {
  return error?.response?.data?.detail?.message || error?.message || t('errors.unknown')
}

function openCreateSshCommand() {
  editingSshCommandId.value = ''
  sshCommandForm.value = { name: '', command: '', description: '', tag: 'general' }
  sshCommandDialogVisible.value = true
}

function openEditSshCommand(command: RobotSshCommand) {
  editingSshCommandId.value = command.id
  sshCommandForm.value = {
    name: command.name,
    command: command.command,
    description: command.description || '',
    tag: command.tag || 'general'
  }
  sshCommandDialogVisible.value = true
}

async function saveSshCommand() {
  const payload = {
    name: sshCommandForm.value.name.trim(),
    command: sshCommandForm.value.command.trim(),
    description: sshCommandForm.value.description.trim(),
    tag: sshCommandForm.value.tag
  }
  if (!payload.name) {
    ElMessage.warning(t('devices.workbench.command.enterName'))
    return
  }
  if (!payload.command) {
    ElMessage.warning(t('devices.workbench.command.enterContent'))
    return
  }

  sshCommandSaving.value = true
  try {
    const response = editingSshCommandId.value
      ? await robotApi.updateSshCommand(editingSshCommandId.value, payload)
      : await robotApi.createSshCommand(payload)
    sshCommandDialogVisible.value = false
    emit('saved', response.data)
    ElMessage.success(t(editingSshCommandId.value ? 'devices.workbench.command.updated' : 'devices.workbench.command.added'))
  } catch (error: any) {
    ElMessage.error(t('devices.workbench.command.saveFailed', { error: normalizeError(error) }))
  } finally {
    sshCommandSaving.value = false
  }
}

async function removeSshCommand(command: RobotSshCommand) {
  try {
    await ElMessageBox.confirm(
      t('devices.workbench.command.deleteConfirm', { name: command.name }),
      t('devices.workbench.command.deleteTitle'),
      { type: 'warning', confirmButtonText: t('common.actions.delete'), cancelButtonText: t('common.actions.cancel') }
    )
    await robotApi.deleteSshCommand(command.id)
    emit('deleted', command.id)
    ElMessage.success(t('devices.workbench.command.deleted'))
  } catch (error: any) {
    if (error === 'cancel' || error === 'close') return
    ElMessage.error(t('devices.workbench.command.deleteFailed', { error: normalizeError(error) }))
  }
}

defineExpose({ create: openCreateSshCommand, edit: openEditSshCommand, remove: removeSshCommand })
</script>

<style scoped>
.command-field {
  display: grid;
  gap: 7px;
  min-width: 0;
  color: var(--console-muted);
  font-size: 12px;
  font-weight: 600;
}

.command-field-title {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
}

.command-field-title small {
  color: #9aa3b2;
  font-size: 11px;
  font-weight: 400;
}

.ssh-command-dialog-form {
  display: grid;
  gap: 16px;
}
</style>
