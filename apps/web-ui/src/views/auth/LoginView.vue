<template>
  <main class="login-page">
    <LocaleSwitcher class="login-locale-switcher" variant="dark" />
    <section class="login-visual" aria-hidden="true">
      <div class="login-brand">
        <img class="login-brand-mark" :src="opentronsMark" alt="" />
        <span>Opentrons Test Engine</span>
      </div>
    </section>

    <section class="login-panel">
      <div class="login-form-wrap">
        <div class="login-brand login-mobile-brand">
          <img class="login-brand-mark" :src="opentronsMark" alt="" />
          <span>Opentrons Test Engine</span>
        </div>
        <div class="login-heading">
          <span class="login-heading-icon"><ShieldCheck :size="20" aria-hidden="true" /></span>
          <div>
            <p>{{ t('auth.login.secureAccess') }}</p>
            <h1>{{ t('auth.login.title') }}</h1>
          </div>
        </div>

        <form class="login-form" @submit.prevent="submit">
          <label>
            <span>{{ t('auth.login.account') }}</span>
            <div class="login-input">
              <UserRound :size="18" aria-hidden="true" />
              <input
                ref="usernameInput"
                v-model.trim="username"
                name="username"
                autocomplete="username"
                maxlength="254"
                :placeholder="t('auth.login.accountPlaceholder')"
                :disabled="submitting"
                required
              />
            </div>
          </label>

          <label>
            <span>{{ t('auth.login.password') }}</span>
            <div class="login-input">
              <LockKeyhole :size="18" aria-hidden="true" />
              <input
                v-model="password"
                name="password"
                :type="showPassword ? 'text' : 'password'"
                autocomplete="current-password"
                maxlength="256"
                :placeholder="t('auth.login.passwordPlaceholder')"
                :disabled="submitting"
                required
              />
              <button type="button" :aria-label="showPassword ? t('auth.login.hidePassword') : t('auth.login.showPassword')" @click="showPassword = !showPassword">
                <EyeOff v-if="showPassword" :size="17" aria-hidden="true" />
                <Eye v-else :size="17" aria-hidden="true" />
              </button>
            </div>
          </label>

          <p v-if="errorMessage" class="login-error" role="alert">
            <CircleAlert :size="16" aria-hidden="true" />
            <span>{{ errorMessage }}</span>
          </p>

          <button class="login-submit" type="submit" :disabled="submitting || !username || !password">
            <LoaderCircle v-if="submitting" class="is-spinning" :size="18" aria-hidden="true" />
            <LogIn v-else :size="18" aria-hidden="true" />
            {{ submitting ? t('auth.login.submitting') : t('auth.login.submit') }}
          </button>
        </form>
        <PasswordReset />
        <p class="login-register-link">
          <router-link to="/register">{{ t('auth.register.createAccount') }}</router-link>
        </p>
      </div>
    </section>
  </main>
</template>

<script setup lang="ts">
import PasswordReset from './PasswordReset.vue'
import axios from 'axios'
import { nextTick, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  CircleAlert,
  Eye,
  EyeOff,
  LoaderCircle,
  LockKeyhole,
  LogIn,
  ShieldCheck,
  UserRound,
} from '@lucide/vue'
import opentronsMark from '@/assets/dashboard/opentrons-mark.svg'
import { canAccessPath, defaultPathForRole } from '@/scripts/access/permissions'
import { useAuthStore } from '@/scripts/stores/auth'
import { useAppLocale } from '@/i18n'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const { t } = useAppLocale()
const usernameInput = ref<HTMLInputElement | null>(null)
const username = ref('')
const password = ref('')
const showPassword = ref(false)
const submitting = ref(false)
const errorMessage = ref('')

function resolvePostLoginPath(value: unknown): string {
  const fallback = defaultPathForRole(authStore.permissions, authStore.user?.role)
  const path = typeof value === 'string' ? value : fallback
  if (!path.startsWith('/') || path.startsWith('//') || path === '/login' || path === '/register') {
    return fallback
  }
  return canAccessPath(authStore.permissions, authStore.user?.role, path) ? path : fallback
}

async function submit(): Promise<void> {
  if (submitting.value || !username.value || !password.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    await authStore.login(username.value, password.value)
    await router.replace(resolvePostLoginPath(route.query.redirect))
  } catch (error) {
    const status = axios.isAxiosError(error) ? error.response?.status : undefined
    // Backend down / Vite proxy miss often surfaces as no response, 404, or gateway errors —
    // never treat those as bad credentials.
    const backendDown = !axios.isAxiosError(error)
      || error.response == null
      || status === 404
      || status === 502
      || status === 504
      || status === 500
    if (backendDown) errorMessage.value = t('auth.login.backendUnreachable')
    else if (status === 429) errorMessage.value = t('auth.login.tooManyAttempts')
    else if (status === 503) errorMessage.value = t('auth.login.serviceUnavailable')
    else errorMessage.value = t('auth.login.invalidCredentials')
    password.value = ''
    await nextTick()
  } finally {
    submitting.value = false
  }
}

onMounted(() => usernameInput.value?.focus())
</script>

<style scoped>
.login-page { position: relative; min-height: 100vh; overflow: hidden; display: grid; place-items: center; color: #d7eef8; background: radial-gradient(circle at 12% 8%, rgba(56, 196, 232, 0.22), transparent 26%), radial-gradient(circle at 86% 0%, rgba(46, 122, 214, 0.24), transparent 30%), radial-gradient(circle at 72% 78%, rgba(20, 92, 140, 0.2), transparent 34%), linear-gradient(180deg, #06111b 0%, #081827 48%, #07131f 100%); }
.login-locale-switcher { position: absolute; z-index: 3; top: 24px; right: 24px; }
.login-visual { position: absolute; inset: 0; overflow: hidden; padding: 42px 54px 34px; pointer-events: none; }
.login-brand { display: flex; align-items: center; gap: 12px; position: relative; z-index: 2; color: #eef9ff; font-size: 20px; font-weight: 800; letter-spacing: 0.01em; line-height: 1.2; }
.login-brand-mark { width: 42px; height: 42px; flex: none; }
.login-mobile-brand { display: none; }
.login-panel { position: relative; z-index: 2; width: 100%; min-height: 100vh; display: grid; place-items: center; padding: 40px 24px; }
.login-form-wrap { width: min(100%, 410px); padding: 36px; border: 1px solid rgba(186, 236, 250, 0.28); border-radius: 20px; background: linear-gradient(180deg, rgba(255,255,255,0.14), rgba(255,255,255,0.04)), rgba(10, 28, 42, 0.48); box-shadow: inset 0 1px 0 rgba(255,255,255,0.22), 0 18px 40px rgba(0, 8, 18, 0.22); backdrop-filter: blur(22px) saturate(1.45); }
.login-heading { display: flex; align-items: center; gap: 13px; margin-bottom: 34px; }
.login-heading-icon { width: 42px; height: 42px; display: grid; place-items: center; border-radius: 12px; background: rgba(90, 208, 240, 0.14); color: #9fe7ff; }
.login-heading p { margin: 0 0 5px; color: #5ad0f0; font-size: 10px; font-weight: 800; }
.login-heading h1 { margin: 0; color: #f3fbff; font-size: 25px; line-height: 1.2; letter-spacing: 0; }
.login-form { display: grid; gap: 21px; }
.login-form label { display: grid; gap: 8px; color: #c5deea; font-size: 12px; font-weight: 700; }
.login-input { height: 46px; display: flex; align-items: center; gap: 10px; padding: 0 13px; border: 1px solid rgba(186, 236, 250, 0.22); border-radius: 12px; background: rgba(8, 24, 38, 0.55); color: #8fb6c7; transition: border-color .18s, box-shadow .18s; }
.login-input:focus-within { border-color: #5ad0f0; box-shadow: 0 0 0 3px rgba(90,208,240,.16); color: #9fe7ff; }
.login-input input { min-width: 0; flex: 1; height: 100%; border: 0; outline: 0; background: transparent; color: #e8f6fc; font: inherit; font-weight: 500; }
.login-input input::placeholder { color: #6f93a4; }
.login-input button { width: 30px; height: 30px; display: grid; place-items: center; border: 0; border-radius: 8px; background: transparent; color: #8fb6c7; cursor: pointer; }
.login-input button:hover { background: rgba(255,255,255,0.08); color: #e8f6fc; }
.login-error { min-width: 0; display: flex; align-items: flex-start; gap: 8px; margin: -3px 0 0; padding: 10px 12px; border-left: 3px solid #ff8f8f; background: rgba(198, 63, 63, 0.16); color: #ffb4a8; font-size: 12px; line-height: 1.5; }
.login-error svg { flex: 0 0 auto; margin-top: 1px; }
.login-submit { height: 46px; display: flex; align-items: center; justify-content: center; gap: 8px; border: 1px solid rgba(92, 214, 255, 0.45); border-radius: 999px; background: linear-gradient(180deg, rgba(120, 220, 255, 0.24), rgba(255, 255, 255, 0.08)), rgba(16, 58, 82, 0.46); color: #e7f7ff; font-size: 13px; font-weight: 750; cursor: pointer; }
.login-submit:hover:not(:disabled) { border-color: rgba(92, 214, 255, 0.78); }
.login-submit:disabled { opacity: .58; cursor: not-allowed; }
.login-register-link { margin: 18px 0 0; text-align: center; font-size: 13px; }
.login-register-link a { color: #9fe7ff; text-decoration: none; font-weight: 650; }
.is-spinning { animation: login-spin 1s linear infinite; }
@keyframes login-spin { to { transform: rotate(360deg); } }
@media (max-width: 820px) {
  .login-page { display: block; }
  .login-visual { display: none; }
  .login-panel { min-height: 100vh; padding: 32px 24px; align-items: center; }
  .login-form-wrap { padding: 28px 22px; }
  .login-mobile-brand { display: flex; margin-bottom: 36px; }
}
@media (max-width: 420px) { .login-panel { padding: 28px 20px; } .login-heading h1 { font-size: 22px; } }
</style>
