import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import { pinia } from '@/scripts/stores'
import { useAuthStore } from '@/scripts/stores/auth'
import { i18n } from '@/i18n'
import { canAccessPath, defaultPathForRole } from '@/scripts/access/permissions'
import { isLocalPipSettingsPreview } from './pipSettingsPreview'

const DEFAULT_FAVICON = '/favicon.png'
const AGENT_FAVICON = '/agent-favicon.svg'
const TESTING_FAVICON = '/testing-favicon.svg'
const VERSION_FAVICON = '/versions-favicon.svg'
const ECN_FAVICON = '/ecn-favicon.svg'
const productionTestingMeta = {
  titleKey: 'titles.testing',
  favicon: TESTING_FAVICON,
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/auth/LoginView.vue'),
    meta: { standalone: true, public: true, titleKey: 'titles.login', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/register',
    name: 'Register',
    component: () => import('@/views/auth/RegisterView.vue'),
    meta: { standalone: true, public: true, titleKey: 'titles.register', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/',
    name: 'Platform',
    component: () => import('@/views/dashboard/DashboardView.vue'),
    props: { mode: 'dashboard' },
    meta: { standalone: true, titleKey: 'titles.platform', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/downloads',
    name: 'Downloads',
    component: () => import('@/views/dashboard/DashboardView.vue'),
    props: { mode: 'downloads' },
    meta: { standalone: true, titleKey: 'titles.downloads', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/versions',
    name: 'Versions',
    component: () => import('@/views/version_modules/WorkflowManagementView.vue'),
    meta: { standalone: true, titleKey: 'titles.versions', favicon: VERSION_FAVICON },
  },
  {
    path: '/test-versions',
    name: 'TestVersions',
    component: () => import('@/views/version_modules/TestVersionsView.vue'),
    meta: { standalone: true, titleKey: 'titles.testVersions', favicon: VERSION_FAVICON },
  },
  {
    path: '/agent',
    name: 'ProductionAgent',
    component: () => import('@/views/agent/ProductionAgentView.vue'),
    meta: { standalone: true, titleKey: 'titles.agent', favicon: AGENT_FAVICON },
  },
  {
    path: '/production/defect-search',
    name: 'DefectAnalysis',
    redirect: to => {
      const hasKnowledgeFilters = ['q', 'product', 'station', 'code', 'defect_code', 'action'].some(key => to.query[key])
      return { name: hasKnowledgeFilters ? 'DefectSearch' : 'TestFailures' }
    },
  },
  {
    path: '/production/defect-search/test-failures',
    name: 'TestFailures',
    component: () => import('@/views/production_modules/TestFailuresView.vue'),
    meta: { standalone: true, titleKey: 'titles.testFailures', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/defect-search/knowledge',
    name: 'DefectSearch',
    component: () => import('@/views/production_modules/DefectSearchView.vue'),
    meta: { standalone: true, titleKey: 'titles.defectSearch', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/gripper-pmi-lifetime',
    name: 'GripperPmiLifetime',
    component: () => import('@/views/production_modules/GripperPmiLifetimeView.vue'),
    meta: { standalone: true, titleKey: 'titles.gripperPmiLifetime', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/dashboard',
    name: 'LifetimeDashboard',
    component: () => import('@/views/production_modules/LifetimeDashboardView.vue'),
    meta: { standalone: true, titleKey: 'titles.lifetimeDashboard', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/gripper-devices',
    name: 'GripperDevices',
    component: () => import('@/views/production_modules/GripperDevicesView.vue'),
    meta: { standalone: true, titleKey: 'titles.gripperTestOverview', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/ot3-pmi',
    name: 'Ot3PmiOverview',
    component: () => import('@/views/production_modules/Ot3PmiOverviewView.vue'),
    meta: { standalone: true, titleKey: 'titles.ot3PmiOverview', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/ot3-pmi/upload',
    name: 'Ot3PmiUpload',
    component: () => import('@/views/production_modules/Ot3PmiUploadView.vue'),
    meta: { standalone: true, titleKey: 'titles.ot3PmiOverview', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/ot3-pmi/monitor',
    name: 'Ot3PmiMonitor',
    component: () => import('@/views/production_modules/Ot3PmiMonitorView.vue'),
    meta: { standalone: true, titleKey: 'titles.ot3PmiMonitor', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/device-details',
    name: 'AgingDeviceDetails',
    redirect: to => ({ name: 'GripperMachineMonitor', query: to.query, hash: to.hash }),
  },
  {
    path: '/production/aging-validation/gripper-devices/monitor',
    name: 'GripperMachineMonitor',
    component: () => import('@/views/production_modules/GripperMachineMonitorView.vue'),
    meta: { standalone: true, titleKey: 'titles.gripperMachineMonitor', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/scripts',
    name: 'AgingScriptRunner',
    component: () => import('@/views/production_modules/AgingScriptRunnerView.vue'),
    meta: { standalone: true, titleKey: 'titles.agingScripts', favicon: TESTING_FAVICON },
  },
  {
    path: '/production/aging-validation/ot3-download',
    name: 'OT3DataDownload',
    component: () => import('@/views/production_modules/OT3DataDownloadView.vue'),
    meta: { standalone: true, titleKey: 'titles.ot3Download', favicon: TESTING_FAVICON },
  },
  {
    path: '/tools/bridge-gpt-token',
    name: 'BridgeGptToken',
    component: () => import('@/views/tools/BridgeGptTokenView.vue'),
    meta: { standalone: true, titleKey: 'titles.bridgeGptToken', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/tools/pip-settings-review',
    name: 'PipSettingsReview',
    component: () => import('@/views/tools/PipSettingsReviewView.vue'),
    meta: { standalone: true, titleKey: 'titles.pipSettingsReview', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/home',
    name: 'Home',
    component: () => import('@/views/dashboard/HomeView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/devices',
    name: 'Devices',
    component: () => import('@/views/devices/DevicesView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/devices/software',
    name: 'DeviceSoftware',
    component: () => import('@/views/devices/SoftwareManagementView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/devices/logs',
    name: 'robot-logs',
    component: () => import('@/views/devices/RobotLogsView.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/devices/control',
    name: 'DeviceControl',
    component: () => import('@/views/devices/DeviceControlView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/test-cases',
    name: 'TestCases',
    component: () => import('@/views/test_modules/TestCaseManagementView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/test-cases/parallelism',
    name: 'ParallelismTests',
    component: () => import('@/views/test_modules/ParallelismView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/test-cases/protocol',
    name: 'ProtocolTests',
    component: () => import('@/views/test_modules/ProtocolTestView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/test-cases/protocol/odd',
    name: 'ProtocolOddWorkspace',
    component: () => import('@/views/test_modules/ProtocolOddWorkspaceView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data',
    name: 'Data',
    component: () => import('@/views/data/DataView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/uploads',
    name: 'UploadRecords',
    component: () => import('@/views/data/UploadRecordsView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/products',
    name: 'ProductManagement',
    component: () => import('@/views/data/ProductManagementView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/analysis',
    name: 'DataAnalysis',
    component: () => import('@/views/data/PipetteGravAnalysisView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/analysis/pipette-assembly-qc',
    name: 'PipetteAssemblyQcAnalysis',
    component: () => import('@/views/data/PipetteAssemblyQcAnalysisView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/analysis/robot-assembly-qc',
    name: 'RobotAssemblyQcAnalysis',
    component: () => import('@/views/data/RobotAssemblyQcAnalysisView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/links',
    name: 'DataLinks',
    component: () => import('@/views/data/DataLinksView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/data/ot3-download',
    redirect: to => ({ name: 'OT3DataDownload', query: to.query, hash: to.hash }),
  },
  {
    path: '/information/ecn',
    name: 'InformationEcn',
    component: () => import('@/views/modules/ecn/EcnView.vue'),
    meta: { standalone: true, titleKey: 'titles.ecn', favicon: ECN_FAVICON },
  },
  {
    path: '/information/contact-letters',
    name: 'InformationContactLetters',
    component: () => import('@/views/modules/contact_letters/ContactLettersView.vue'),
    meta: { standalone: true, titleKey: 'titles.contactLetters', favicon: DEFAULT_FAVICON },
  },
  {
    path: '/settings',
    name: 'Settings',
    component: () => import('@/views/dashboard/SettingsView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/messages',
    name: 'Messages',
    component: () => import('@/views/dashboard/MessagesView.vue'),
    meta: productionTestingMeta,
  },
  {
    path: '/message/:id',
    name: 'MessageDetail',
    component: () => import('@/views/dashboard/MessageDetailView.vue'),
    meta: productionTestingMeta,
  },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

function defaultAuthenticatedPath(authStore = useAuthStore(pinia)): string {
  return defaultPathForRole(authStore.permissions, authStore.user?.role)
}

function safeInternalPath(value: unknown, fallback: string): string {
  const path = typeof value === 'string' ? value : fallback
  if (!path.startsWith('/') || path.startsWith('//')) return fallback
  if (path === '/login' || path === '/register') return fallback
  return path
}

router.beforeEach(async (to) => {
  // Allow a read-only preview of the bundled snapshot on the local Vite server.
  // Production builds and non-local hosts always continue through authentication.
  if (isLocalPipSettingsPreview(to)) return true

  const authStore = useAuthStore(pinia)

  // The login screen must remain usable while the backend is starting or unavailable.
  // An existing in-memory session is still handled by the normal restore path.
  if ((to.name === 'Login' || to.name === 'Register') && !authStore.initialized) return true

  await authStore.restore()
  if (to.meta.public) {
    if ((to.name === 'Login' || to.name === 'Register') && authStore.authenticated) {
      const defaultPath = defaultAuthenticatedPath(authStore)
      return safeInternalPath(to.query.redirect, defaultPath)
    }
    return true
  }
  if (!authStore.authenticated) {
    return { name: 'Login', query: { redirect: to.fullPath } }
  }
  if (!canAccessPath(authStore.permissions, authStore.user?.role, to.path)) {
    return defaultAuthenticatedPath(authStore)
  }
  return true
})

function updateDocumentMetadata(to: typeof router.currentRoute.value): void {
  const titleKey = typeof to.meta.titleKey === 'string' ? to.meta.titleKey : 'titles.platform'
  const title = String(i18n.global.t(titleKey))
  const favicon = typeof to.meta.favicon === 'string' ? to.meta.favicon : DEFAULT_FAVICON
  document.title = title

  let faviconLink = document.querySelector<HTMLLinkElement>('#app-favicon')
  if (!faviconLink) {
    faviconLink = document.createElement('link')
    faviconLink.id = 'app-favicon'
    faviconLink.rel = 'icon'
    document.head.appendChild(faviconLink)
  }
  faviconLink.type = favicon.endsWith('.svg') ? 'image/svg+xml' : 'image/png'
  faviconLink.href = favicon
}

router.afterEach((to) => {
  updateDocumentMetadata(to)
})

if (typeof window !== 'undefined') {
  window.addEventListener('production-platform-locale-change', () => {
    updateDocumentMetadata(router.currentRoute.value)
  })
}

export default router
