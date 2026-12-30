<template>
  <main class="register-page">
    <LocaleSwitcher class="register-locale-switcher" variant="dark" />
    <section class="register-panel">
      <div class="register-form-wrap">
        <div class="register-brand">
          <img class="register-brand-mark" :src="opentronsMark" alt="" />
          <span>Opentrons Test Engine</span>
        </div>
        <div class="register-heading">
          <h1>{{ t('auth.register.title') }}</h1>
          <p>{{ t('auth.register.subtitle') }}</p>
        </div>

        <form class="register-form" @submit.prevent="submit">
          <label>
            <span>{{ t('accounts.email') }}</span>
            <input
              ref="emailInput"
              v-model.trim="email"
              type="email"
              name="email"
              autocomplete="username"
              maxlength="254"
              :placeholder="t('auth.register.emailPlaceholder')"
              :disabled="submitting"
              required
              @focus="focusEmailLocalPart"
            />
          </label>

          <label>
            <span>{{ t('accounts.displayName') }}</span>
            <input
              v-model.trim="displayName"
              type="text"
              name="display_name"
              autocomplete="name"
              maxlength="120"
              :placeholder="t('auth.register.namePlaceholder')"
              :disabled="submitting"
              required
            />
          </label>

          <label>
            <span>{{ t('accounts.role') }}</span>
            <select v-model="role" :disabled="submitting" :aria-label="t('accounts.role')">
              <option v-for="option in roles" :key="option" :value="option">
                {{ t(`accounts.${option}`) }}
              </option>
            </select>
          </label>

          <label>
            <span>{{ t('accounts.password') }}</span>
            <input
              v-model="password"
              type="password"
              name="password"
              autocomplete="new-password"
              maxlength="256"
              :placeholder="t('auth.register.passwordPlaceholder')"
              :disabled="submitting"
              required
            />
          </label>

          <label>
            <span>{{ t('accounts.repeatPassword') }}</span>
            <input
              v-model="passwordConfirm"
              type="password"
              name="password_confirm"
              autocomplete="new-password"
              maxlength="256"
              :placeholder="t('auth.register.confirmPlaceholder')"
              :disabled="submitting"
              required
            />
          </label>

          <p v-if="errorMessage" class="register-error" role="alert">{{ errorMessage }}</p>
          <p v-if="successMessage" class="register-success" role="status">{{ successMessage }}</p>

          <button class="register-submit" type="submit" :disabled="submitting || !canSubmit">
            {{ submitting ? t('auth.register.submitting') : t('auth.register.submit') }}
          </button>
        </form>

        <p class="register-footer">
          <router-link to="/login">{{ t('auth.register.backToLogin') }}</router-link>
        </p>
      </div>
    </section>
  </main>
</template>

<script setup lang="ts">
import axios from 'axios'
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import opentronsMark from '@/assets/dashboard/opentrons-mark.svg'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'
import { authApi } from '@/scripts/api/auth'
import { useAppLocale } from '@/i18n'

const router = useRouter()
const { t } = useAppLocale()
const roles = ['engineer', 'operator'] as const
const emailInput = ref<HTMLInputElement | null>(null)
const email = ref('@opentrons.com')
const displayName = ref('')
const role = ref<'engineer' | 'operator'>('operator')
const password = ref('')
const passwordConfirm = ref('')
const submitting = ref(false)
const errorMessage = ref('')
const successMessage = ref('')

const canSubmit = computed(() =>
  Boolean(email.value && displayName.value && password.value && passwordConfirm.value),
)

function focusEmailLocalPart(): void {
  const input = emailInput.value
  if (!input) return
  const suffix = '@opentrons.com'
  const caret = email.value.endsWith(suffix) ? email.value.length - suffix.length : email.value.length
  requestAnimationFrame(() => input.setSelectionRange(caret, caret))
}

onMounted(async () => {
  await nextTick()
  emailInput.value?.focus()
  focusEmailLocalPart()
})

async function submit(): Promise<void> {
  if (submitting.value || !canSubmit.value) return
  errorMessage.value = ''
  successMessage.value = ''
  if (password.value !== passwordConfirm.value) {
    errorMessage.value = t('accounts.passwordMismatch')
    return
  }
  if (password.value.length < 6) {
    errorMessage.value = t('accounts.passwordTooShort')
    return
  }
  submitting.value = true
  try {
    await authApi.register({
      email: email.value,
      display_name: displayName.value,
      role: role.value,
      password: password.value,
      password_confirm: passwordConfirm.value,
    })
    successMessage.value = t('auth.register.success')
    window.setTimeout(() => {
      void router.replace({ name: 'Login' })
    }, 900)
  } catch (error) {
    const status = axios.isAxiosError(error) ? error.response?.status : undefined
    if (status === 409) errorMessage.value = t('auth.register.duplicate')
    else if (status === 422) errorMessage.value = t('auth.register.invalid')
    else errorMessage.value = t('auth.register.failed')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.register-page {
  position: relative;
  min-height: 100vh;
  display: grid;
  place-items: center;
  color: #d7eef8;
  background:
    radial-gradient(circle at 12% 8%, rgba(56, 196, 232, 0.22), transparent 26%),
    radial-gradient(circle at 86% 0%, rgba(46, 122, 214, 0.24), transparent 30%),
    linear-gradient(180deg, #06111b 0%, #081827 48%, #07131f 100%);
}
.register-locale-switcher {
  position: absolute;
  top: 24px;
  right: 24px;
  z-index: 2;
}
.register-panel {
  width: 100%;
  padding: 40px 24px;
}
.register-form-wrap {
  width: min(100%, 430px);
  margin: 0 auto;
  padding: 32px;
  border: 1px solid rgba(186, 236, 250, 0.28);
  border-radius: 20px;
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.04)),
    rgba(10, 28, 42, 0.48);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.22),
    0 18px 40px rgba(0, 8, 18, 0.22);
  backdrop-filter: blur(22px) saturate(1.45);
}
.register-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 28px;
  color: #eef9ff;
  font-size: 18px;
  font-weight: 800;
  letter-spacing: 0.01em;
  line-height: 1.2;
}
.register-brand-mark {
  width: 36px;
  height: 36px;
  flex: none;
}
.register-heading h1 {
  margin: 0 0 8px;
  color: #f3fbff;
  font-size: 24px;
}
.register-heading p {
  margin: 0 0 24px;
  color: #8fb6c7;
  font-size: 13px;
  line-height: 1.5;
}
.register-form {
  display: grid;
  gap: 16px;
}
.register-form label {
  display: grid;
  gap: 8px;
  color: #c5deea;
  font-size: 12px;
  font-weight: 700;
}
.register-form input,
.register-form select {
  height: 44px;
  padding: 0 12px;
  border: 1px solid rgba(186, 236, 250, 0.22);
  border-radius: 12px;
  background: rgba(8, 24, 38, 0.55);
  color: #e8f6fc;
  font: inherit;
}
.register-form input:focus,
.register-form select:focus {
  outline: 0;
  border-color: #5ad0f0;
  box-shadow: 0 0 0 3px rgba(90, 208, 240, 0.16);
}
.register-error,
.register-success {
  margin: 0;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.5;
}
.register-error {
  border-left: 3px solid #c63f3f;
  background: rgba(198, 63, 63, 0.16);
  color: #ffb4a8;
}
.register-success {
  border-left: 3px solid #1f7a4d;
  background: rgba(31, 122, 77, 0.18);
  color: #8fe0b3;
}
.register-submit {
  height: 46px;
  border: 0;
  border: 1px solid rgba(92, 214, 255, 0.45);
  border-radius: 999px;
  background:
    linear-gradient(180deg, rgba(120, 220, 255, 0.24), rgba(255, 255, 255, 0.08)),
    rgba(16, 58, 82, 0.46);
  color: #e7f7ff;
  font-size: 13px;
  font-weight: 750;
  cursor: pointer;
}
.register-submit:disabled {
  opacity: 0.58;
  cursor: not-allowed;
}
.register-footer {
  margin: 18px 0 0;
  text-align: center;
  font-size: 13px;
}
.register-footer a {
  color: #9fe7ff;
  text-decoration: none;
  font-weight: 650;
}
</style>
