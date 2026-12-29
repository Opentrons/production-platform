<template>
  <el-dropdown trigger="click" placement="bottom-end" @command="onCommand">
    <button class="menu-trigger" type="button" :aria-label="t('testTree.actions', { name })">
      <Ellipsis :size="17" aria-hidden="true" />
    </button>
    <template #dropdown>
      <el-dropdown-menu>
        <el-dropdown-item command="edit" :icon="Edit">{{ t('common.actions.edit') }}</el-dropdown-item>
        <el-dropdown-item command="delete" class="delete-action" :icon="Delete">
          {{ t('common.actions.delete') }}
        </el-dropdown-item>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<script setup lang="ts">
import { Delete, Edit } from '@element-plus/icons-vue'
import { Ellipsis } from '@lucide/vue'
import { useI18n } from 'vue-i18n'

defineProps<{ name: string }>()
const emit = defineEmits<{ (event: 'edit'): void; (event: 'delete'): void }>()
const { t } = useI18n()

function onCommand(command: string) {
  if (command === 'edit') emit('edit')
  if (command === 'delete') emit('delete')
}
</script>

<style scoped>
.menu-trigger {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 5px;
  color: #62748a;
  cursor: pointer;
  background: transparent;
}
.menu-trigger:hover, .menu-trigger[aria-expanded="true"] {
  background: #e1e9f3;
  color: #173c66;
}
.delete-action {
  color: var(--el-color-danger);
}
</style>
