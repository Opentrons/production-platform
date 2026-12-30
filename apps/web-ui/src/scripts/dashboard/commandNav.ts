import { computed } from 'vue'
import { hasModule } from '@/scripts/access/permissions'
import { useAuthStore } from '@/scripts/stores/auth'
import { dashboardMessages, type DashboardLocale } from '@/i18n/locales/dashboard'
import { useAppLocale } from '@/i18n'

export type CommandNavItem = {
  label: string
  href: string
  external?: boolean
}

export type CommandNavGroup = {
  id: string
  label: string
  items: CommandNavItem[]
}

function withTrailingSlash(value: string): string {
  return value.endsWith('/') ? value : `${value}/`
}

export function useCommandNav() {
  const { locale, t } = useAppLocale()
  const authStore = useAuthStore()
  const dashboardLocale = computed<DashboardLocale>(() => locale.value === 'en-US' ? 'en' : 'zh')
  const copy = computed(() => dashboardMessages[dashboardLocale.value])
  const productionAgentUrl = import.meta.env.VITE_PRODUCTION_AGENT_URL || ''
  const productionAgentBaseUrl = productionAgentUrl ? withTrailingSlash(productionAgentUrl) : '/agent'

  const navGroups = computed<CommandNavGroup[]>(() => {
    const groups: CommandNavGroup[] = []
    const canShowProductLine = hasModule(authStore.permissions, authStore.user?.role, 'product_line_tests')
    const canShowVersions = hasModule(authStore.permissions, authStore.user?.role, 'versions')
    const canShowEngineeringChanges = hasModule(authStore.permissions, authStore.user?.role, 'engineering_changes')
    const canShowOnlineTools = hasModule(authStore.permissions, authStore.user?.role, 'online_tools')
    const canShowDownloads = hasModule(authStore.permissions, authStore.user?.role, 'downloads')
    const canShowAgent = hasModule(authStore.permissions, authStore.user?.role, 'agent')
    const canShowDefect = hasModule(authStore.permissions, authStore.user?.role, 'defect_analysis')
    const canShowSettings = hasModule(authStore.permissions, authStore.user?.role, 'system_settings')
      || hasModule(authStore.permissions, authStore.user?.role, 'account_management')
      || hasModule(authStore.permissions, authStore.user?.role, 'access_permissions')

    if (canShowProductLine) {
      groups.push({
        id: 'testing',
        label: copy.value.command.groups.testing,
        items: [
          { label: copy.value.nav.dataAutomationUpload, href: '/data/uploads' },
          { label: copy.value.nav.deviceManagement, href: '/devices' },
          { label: copy.value.nav.softwareManagement, href: '/devices/software' },
          { label: copy.value.nav.testManagement, href: '/test-cases' },
          { label: t('layout.nav.protocolTests'), href: '/test-cases/protocol' },
          { label: t('layout.nav.parallelism'), href: '/test-cases/parallelism' },
          { label: copy.value.nav.dataManagement, href: '/data' },
          { label: t('layout.nav.analysis'), href: '/data/analysis' },
          { label: t('layout.nav.links'), href: '/data/links' },
        ],
      })
    }
    if (canShowVersions) {
      groups.push({
        id: 'versions',
        label: copy.value.command.groups.versions,
        items: [
          { label: copy.value.nav.versionChecks, href: '/versions' },
          { label: copy.value.nav.testVersions, href: '/test-versions' },
        ],
      })
    }
    if (canShowEngineeringChanges) {
      groups.push({
        id: 'engineering',
        label: copy.value.command.groups.engineering,
        items: [
          { label: copy.value.nav.ecn, href: '/information/ecn' },
          { label: copy.value.nav.contactLetters, href: '/information/contact-letters' },
        ],
      })
    }

    const toolItems: CommandNavItem[] = []
    if (canShowOnlineTools) {
      toolItems.push(
        { label: copy.value.nav.bridgeGptToken, href: '/tools/bridge-gpt-token' },
        { label: copy.value.nav.pipSettingsReview, href: '/tools/pip-settings-review' },
      )
    }
    if (canShowDownloads) toolItems.push({ label: copy.value.nav.downloads, href: '/downloads' })
    if (canShowAgent) {
      toolItems.push({
        label: copy.value.nav.productionAgent,
        href: productionAgentBaseUrl,
        external: Boolean(productionAgentUrl),
      })
    }
    if (canShowDefect) toolItems.push({ label: copy.value.nav.defectAnalysis, href: '/production/defect-search' })
    if (canShowProductLine) toolItems.push({ label: copy.value.nav.agingValidation, href: '/production/aging-validation/dashboard' })
    if (canShowSettings) toolItems.push({ label: t('layout.nav.settings'), href: '/settings' })
    if (canShowProductLine) toolItems.push({ label: t('layout.openMessages'), href: '/messages' })
    if (toolItems.length) {
      groups.push({
        id: 'tools',
        label: copy.value.command.groups.tools,
        items: toolItems,
      })
    }
    return groups
  })

  function isActivePath(href: string, currentPath: string): boolean {
    if (href === '/devices') return currentPath === '/devices' || (currentPath.startsWith('/devices/') && currentPath !== '/devices/software')
    if (href === '/test-cases') return currentPath === '/test-cases'
    if (href === '/data') return currentPath === '/data'
    if (href === '/production/defect-search') return currentPath.startsWith('/production/defect-search')
    if (href === '/production/aging-validation/dashboard') return currentPath.startsWith('/production/aging-validation')
    return currentPath === href || currentPath.startsWith(`${href}/`)
  }

  return { copy, navGroups, isActivePath, dashboardLocale }
}
