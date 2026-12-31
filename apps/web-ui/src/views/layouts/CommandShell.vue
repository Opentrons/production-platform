<template>
  <section class="command-shell command-feature-shell">
    <aside class="command-rail" :aria-label="copy.navigationAria">
      <RouterLink class="command-brand" :to="homePath" :aria-label="copy.brandAria">
        <img class="command-brand-mark" :src="opentronsMark" alt="" />
        <span>Opentrons Test Engine</span>
      </RouterLink>
      <FlexRobotMark />

      <nav class="command-nav">
        <section v-for="group in navGroups" :key="group.id" class="command-nav-group">
          <p>{{ group.label }}</p>
          <template v-for="item in group.items" :key="item.href">
            <a
              v-if="item.external"
              class="glass-nav"
              :href="item.href"
              target="_blank"
              rel="noopener noreferrer"
            >
              {{ item.label }}
            </a>
            <RouterLink
              v-else
              class="glass-nav"
              :class="{ 'is-active': isActivePath(item.href, route.path) }"
              :to="item.href"
            >
              {{ item.label }}
            </RouterLink>
          </template>
        </section>
      </nav>
    </aside>

    <div class="command-main">
      <header class="command-header command-glass">
        <div class="command-feature-heading">
          <RouterLink class="glass-nav is-compact command-home-button" :to="homePath">
            <ArrowLeft :size="15" aria-hidden="true" />
            {{ t('layout.backHome') }}
          </RouterLink>
          <div>
            <p class="command-kicker">Opentrons Test Engine</p>
            <h1>{{ pageTitle }}</h1>
          </div>
        </div>
        <div class="command-header-actions">
          <LocaleSwitcher variant="dark" />
          <AuthUserMenu variant="dark" />
        </div>
      </header>

      <div class="command-feature-stage command-glass">
        <slot />
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ArrowLeft } from '@lucide/vue'
import FlexRobotMark from '@/components/FlexRobotMark.vue'
import opentronsMark from '@/assets/dashboard/opentrons-mark.svg'
import AuthUserMenu from '@/components/AuthUserMenu.vue'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'
import { defaultPathForRole, hasModule } from '@/scripts/access/permissions'
import { useCommandNav } from '@/scripts/dashboard/commandNav'
import { useAuthStore } from '@/scripts/stores/auth'
import { useAppLocale } from '@/i18n'
import '@/styles/dashboard/command-dashboard.css'
import '@/styles/dashboard/command-shell.css'
import '@/styles/dashboard/command-feature-theme.css'

const FEATURE_TITLE_KEYS: Array<[string, string]> = [
  ['/devices/software', 'layout.nav.software'],
  ['/devices/logs', 'robotLogs.title'],
  ['/devices/control', 'layout.nav.devices'],
  ['/devices', 'layout.nav.deviceList'],
  ['/test-cases/parallelism', 'layout.nav.parallelism'],
  ['/test-cases/protocol', 'layout.nav.protocolTests'],
  ['/test-cases', 'layout.nav.terminalTests'],
  ['/data/uploads', 'layout.nav.uploads'],
  ['/data/analysis', 'layout.nav.analysis'],
  ['/data/links', 'layout.nav.links'],
  ['/data/products', 'layout.nav.data'],
  ['/data', 'layout.nav.testData'],
  ['/home', 'titles.testing'],
  ['/settings', 'layout.nav.settings'],
  ['/messages', 'messages.list.title'],
  ['/message/', 'messages.detail.title'],
]

const route = useRoute()
const { t } = useAppLocale()
const authStore = useAuthStore()
const { copy, navGroups, isActivePath } = useCommandNav()

const homePath = computed(() => {
  if (hasModule(authStore.permissions, authStore.user?.role, 'dashboard')) return '/'
  return defaultPathForRole(authStore.permissions, authStore.user?.role)
})

const pageTitle = computed(() => {
  if (route.path === '/downloads') return copy.value.nav.downloads
  if (route.path === '/versions') return copy.value.nav.versionChecks
  const titleKey = typeof route.meta.titleKey === 'string' ? route.meta.titleKey : ''
  if (titleKey && titleKey !== 'titles.testing') {
    return String(t(titleKey)).replace(/\s*\|\s*.*$/, '').replace(/^Productions\s+/i, '')
  }
  const matched = FEATURE_TITLE_KEYS.find(([prefix]) => (
    prefix.endsWith('/') ? route.path.startsWith(prefix) : route.path === prefix || route.path.startsWith(`${prefix}/`)
  ))
  if (matched) return String(t(matched[1])).replace(/\s*\|\s*.*$/, '').replace(/^Productions\s+/i, '')
  return String(t('titles.platform'))
})
</script>
