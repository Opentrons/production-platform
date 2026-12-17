<template>
  <section v-loading="busy" class="permissions">
    <h3>{{ t('permissions.title') }}</h3>
    <p>{{ t('permissions.description') }}</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" class="permissions-alert" />
    <el-alert
      :title="t('permissions.adminLocked')"
      type="info"
      :closable="false"
      show-icon
      class="permissions-alert"
    />

    <div class="permissions-table-wrap">
      <el-table :data="moduleRows" border>
        <el-table-column :label="t('permissions.module')" min-width="220" fixed>
          <template #default="{ row }">
            <div class="module-cell">
              <strong>{{ t(`permissions.modules.${row.module}`) }}</strong>
              <span>{{ t(`permissions.moduleHints.${row.module}`) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column
          v-for="role in roles"
          :key="role"
          :label="t(`accounts.${role}`)"
          min-width="120"
          align="center"
        >
          <template #default="{ row }">
            <el-switch
              :model-value="isEnabled(role, row.module)"
              :disabled="busy || isLocked(role, row.module)"
              @change="(value: string | number | boolean) => toggle(role, row.module, Boolean(value))"
            />
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="permissions-actions">
      <el-button :disabled="busy" @click="resetDefaults">{{ t('permissions.reset') }}</el-button>
      <el-button type="primary" :loading="busy" @click="save">{{ t('permissions.save') }}</el-button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createApiClient } from '@/scripts/api/http'
import { useAuthStore } from '@/scripts/stores/auth'
import { useAppLocale } from '@/i18n'
import {
  ACCESS_MODULES,
  CONFIGURABLE_ROLES,
  DEFAULT_ROLE_PERMISSIONS,
  normalizePermissions,
  type AccessModule,
  type ConfigurableRole,
  type RolePermissions,
} from '@/scripts/access/permissions'
import type { PermissionsResponse } from '@/scripts/api/auth'

const { t } = useAppLocale()
const authStore = useAuthStore()
const api = createApiClient()
const roles = [...CONFIGURABLE_ROLES]
const busy = ref(false)
const error = ref('')
const draft = reactive<RolePermissions>(normalizePermissions())

const moduleRows = computed(() => ACCESS_MODULES.map(module => ({ module })))

function isLocked(role: ConfigurableRole, module: AccessModule): boolean {
  return role === 'admin' && (module === 'account_management' || module === 'access_permissions')
}

function isEnabled(role: ConfigurableRole, module: AccessModule): boolean {
  return (draft[role] || []).includes(module)
}

function toggle(role: ConfigurableRole, module: AccessModule, enabled: boolean) {
  if (isLocked(role, module)) return
  const current = new Set(draft[role] || [])
  if (enabled) current.add(module)
  else current.delete(module)
  draft[role] = ACCESS_MODULES.filter(item => current.has(item))
}

function applyPermissions(permissions: RolePermissions) {
  const normalized = normalizePermissions(permissions)
  for (const role of CONFIGURABLE_ROLES) {
    draft[role] = [...normalized[role]]
  }
}

async function load() {
  busy.value = true
  error.value = ''
  try {
    const { data } = await api.get<PermissionsResponse>('/auth/permissions')
    applyPermissions(data.permissions)
    authStore.permissions = normalizePermissions(data.permissions)
    authStore.permissionsLoaded = true
  } catch {
    error.value = t('permissions.loadFailed')
  } finally {
    busy.value = false
  }
}

async function save() {
  busy.value = true
  error.value = ''
  try {
    const { data } = await api.put<PermissionsResponse>('/auth/permissions', {
      permissions: {
        admin: draft.admin,
        engineer: draft.engineer,
        operator: draft.operator,
        guest: draft.guest,
      },
    })
    applyPermissions(data.permissions)
    authStore.permissions = normalizePermissions(data.permissions)
    authStore.permissionsLoaded = true
    ElMessage.success(t('permissions.saved'))
  } catch {
    error.value = t('permissions.saveFailed')
  } finally {
    busy.value = false
  }
}

function resetDefaults() {
  applyPermissions(DEFAULT_ROLE_PERMISSIONS)
}

onMounted(() => {
  void load()
})
</script>

<style scoped>
.permissions {
  padding: 24px;
}
.permissions p {
  color: #606266;
  margin: 8px 0 0;
}
.permissions-alert {
  margin-top: 14px;
}
.permissions-table-wrap {
  margin-top: 20px;
}
.module-cell {
  display: grid;
  gap: 4px;
}
.module-cell strong {
  color: #17212d;
}
.module-cell span {
  color: #7b8794;
  font-size: 12px;
  line-height: 1.4;
}
.permissions-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 20px;
}
</style>
