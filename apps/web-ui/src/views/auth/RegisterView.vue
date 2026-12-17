<template>
  <main class="register-page">
    <LocaleSwitcher class="register-locale-switcher" variant="surface" />
    <section class="register-panel">
      <div class="register-form-wrap">
        <img class="register-wordmark" :src="productionsLogo" alt="Productions" />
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
import productionsLogo from '@/assets/dashboard/productions-logo.svg'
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
  background: #e9f1f3;
  color: #182126;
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
  border: 1px solid #d5dfe2;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.97);
  box-shadow: 0 20px 54px rgba(47, 66, 73, 0.13);
}
.register-wordmark {
  width: 180px;
  margin-bottom: 28px;
}
.register-heading h1 {
  margin: 0 0 8px;
  font-size: 24px;
}
.register-heading p {
  margin: 0 0 24px;
  color: #607078;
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
  color: #354249;
  font-size: 12px;
  font-weight: 700;
}
.register-form input,
.register-form select {
  height: 44px;
  padding: 0 12px;
  border: 1px solid #cfd9dd;
  border-radius: 6px;
  background: #fff;
  color: #182126;
  font: inherit;
}
.register-form input:focus,
.register-form select:focus {
  outline: 0;
  border-color: #07809a;
  box-shadow: 0 0 0 3px rgba(7, 128, 154, 0.11);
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
  background: #fff3f3;
  color: #9c2f2f;
}
.register-success {
  border-left: 3px solid #1f7a4d;
  background: #edf8f1;
  color: #1f7a4d;
}
.register-submit {
  height: 46px;
  border: 0;
  border-radius: 6px;
  background: #087f96;
  color: #fff;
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
  color: #087f96;
  text-decoration: none;
  font-weight: 650;
}
</style>
