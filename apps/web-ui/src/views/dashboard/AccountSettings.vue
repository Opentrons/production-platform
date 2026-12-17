<template>
  <section v-loading="busy" class="accounts">
    <h3>{{ t('accounts.title') }}</h3>
    <p>{{ t('accounts.createHint') }}</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" class="accounts-alert" />

    <form class="accounts-form" @submit.prevent="create">
      <el-input
        v-model.trim="email"
        type="email"
        :placeholder="t('accounts.email')"
        maxlength="254"
        required
      />
      <el-input
        v-model.trim="displayName"
        :placeholder="t('accounts.displayName')"
        maxlength="120"
        required
      />
      <el-select v-model="role" :aria-label="t('accounts.role')">
        <el-option v-for="item in roles" :key="item" :value="item" :label="t(`accounts.${item}`)" />
      </el-select>
      <el-input
        v-model="password"
        type="password"
        show-password
        :placeholder="t('accounts.password')"
        maxlength="256"
        required
      />
      <el-input
        v-model="passwordConfirm"
        type="password"
        show-password
        :placeholder="t('accounts.repeatPassword')"
        maxlength="256"
        required
      />
      <el-button native-type="submit" type="primary" :disabled="busy || !canCreate">
        {{ t('accounts.add') }}
      </el-button>
    </form>

    <el-table :data="users">
      <el-table-column prop="username" :label="t('accounts.email')" min-width="220" />
      <el-table-column prop="display_name" :label="t('accounts.displayName')" min-width="140" />
      <el-table-column :label="t('accounts.role')" min-width="160">
        <template #default="{ row }">
          <el-select
            :model-value="row.role"
            :disabled="busy"
            @change="(value: string) => changeRole(row, value)"
          >
            <el-option v-if="!roles.includes(row.role)" :value="row.role" :label="row.role" />
            <el-option v-for="item in roles" :key="item" :value="item" :label="t(`accounts.${item}`)" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column :label="t('common.actions.delete')" width="120" align="right">
        <template #default="{ row }">
          <el-button
            type="danger"
            link
            :disabled="busy || row.id === currentUserId"
            @click="remove(row)"
          >
            {{ t('common.actions.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createApiClient } from '@/scripts/api/http'
import { useAuthStore } from '@/scripts/stores/auth'
import { useAppLocale } from '@/i18n'
import type { AuthUser } from '@/scripts/api/auth'

const { t } = useAppLocale()
const authStore = useAuthStore()
const api = createApiClient()
const roles = ['admin', 'engineer', 'operator', 'guest']
const users = ref<AuthUser[]>([])
const email = ref('@opentrons.com')
const displayName = ref('')
const role = ref('operator')
const password = ref('')
const passwordConfirm = ref('')
const busy = ref(false)
const error = ref('')
const currentUserId = computed(() => authStore.user?.id || '')
const canCreate = computed(() =>
  Boolean(email.value && displayName.value && password.value && passwordConfirm.value),
)

async function run(action: () => Promise<void>) {
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch {
    error.value = t('accounts.failed')
  } finally {
    busy.value = false
  }
}

async function load() {
  users.value = (await api.get<AuthUser[]>('/auth/accounts')).data
}

async function create() {
  if (password.value !== passwordConfirm.value) {
    error.value = t('accounts.passwordMismatch')
    return
  }
  if (password.value.length < 6) {
    error.value = t('accounts.passwordTooShort')
    return
  }
  await run(async () => {
    await api.post('/auth/accounts', {
      email: email.value,
      display_name: displayName.value,
      role: role.value,
      password: password.value,
      password_confirm: passwordConfirm.value,
    })
    email.value = '@opentrons.com'
    displayName.value = ''
    password.value = ''
    passwordConfirm.value = ''
    role.value = 'operator'
    await load()
    ElMessage.success(t('accounts.created'))
  })
}

async function changeRole(user: AuthUser, value: string) {
  try {
    await ElMessageBox.confirm(t('accounts.roleWarning'), t('accounts.role'))
  } catch {
    return
  }
  await run(async () => {
    await api.patch(`/auth/accounts/${user.id}`, { role: value })
    await load()
  })
}

async function remove(user: AuthUser) {
  try {
    await ElMessageBox.confirm(
      t('accounts.deleteWarning', { email: user.username }),
      t('common.actions.delete'),
      { type: 'warning' },
    )
  } catch {
    return
  }
  await run(async () => {
    await api.delete(`/auth/accounts/${user.id}`)
    await load()
    ElMessage.success(t('accounts.deleted'))
  })
}

onMounted(() => run(load))
</script>

<style scoped>
.accounts {
  padding: 24px;
}
.accounts-alert {
  margin-top: 12px;
}
.accounts-form {
  display: flex;
  gap: 12px;
  margin: 20px 0;
  flex-wrap: wrap;
}
.accounts-form .el-input {
  max-width: 220px;
}
.el-select {
  width: 160px;
}
p {
  color: #606266;
}
</style>
