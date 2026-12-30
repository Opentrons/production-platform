<template>
  <main class="dashboard-shell">
    <section v-if="isDownloadsView" class="downloads-page">
      <header class="command-downloads-topbar" :aria-label="copy.navigationAria">
        <a class="command-brand" href="/" :aria-label="copy.brandAria">
          <img class="command-brand-mark" :src="opentronsMarkDark" alt="" />
          <span>Opentrons Test Engine</span>
        </a>
        <div class="command-top-actions">
          <a class="glass-nav is-compact" href="/">{{ copy.command.title }}</a>
          <LocaleSwitcher variant="surface" />
          <AuthUserMenu />
        </div>
      </header>

      <section class="downloads-shell" aria-labelledby="downloads-title">
        <div class="downloads-heading resource-page-heading">
          <div>
            <p class="eyebrow">{{ copy.downloads.eyebrow }}</p>
            <h1 id="downloads-title">{{ copy.downloads.title }}</h1>
            <p class="downloads-copy">{{ copy.downloads.introduction }}</p>
          </div>
          <button class="new-upload-button" type="button" @click="openUploadForm">
            <Plus :size="18" aria-hidden="true" />
            {{ copy.downloads.newUpload }}
          </button>
        </div>

        <p v-if="notice.message" class="resource-notice" :class="`is-${notice.type}`" role="status">
          {{ notice.message }}
        </p>

        <div class="project-toolbar">
          <div class="project-count">
            <FolderKanban :size="19" aria-hidden="true" />
            <span>{{ copy.downloads.projectCount(projects.length) }}</span>
          </div>
          <button class="refresh-button" type="button" :disabled="isLoading" @click="loadProjects">
            <RefreshCw :size="16" :class="{ 'is-spinning': isLoading }" aria-hidden="true" />
            {{ copy.downloads.refresh }}
          </button>
        </div>

        <div v-if="isLoading && !projects.length" class="project-state">
          <RefreshCw class="is-spinning" :size="25" aria-hidden="true" />
          <span>{{ copy.downloads.loading }}</span>
        </div>
        <div v-else-if="loadError" class="project-state is-error">
          <CircleAlert :size="25" aria-hidden="true" />
          <strong>{{ copy.downloads.loadFailed }}</strong>
          <span>{{ loadError }}</span>
          <button type="button" @click="loadProjects">{{ copy.downloads.retry }}</button>
        </div>
        <div v-else-if="!projects.length" class="project-state empty-project-state">
          <FolderPlus :size="32" aria-hidden="true" />
          <strong>{{ copy.downloads.emptyTitle }}</strong>
          <span>{{ copy.downloads.emptyDescription }}</span>
          <button type="button" @click="openUploadForm">{{ copy.downloads.createProject }}</button>
        </div>
        <div v-else class="project-list">
          <article v-for="project in projects" :key="project.id" class="project-card">
            <button class="project-card-header" type="button" @click="toggleProject(project.id)">
              <span class="project-folder-icon"><Folder :size="23" aria-hidden="true" /></span>
              <span class="project-card-copy">
                <span class="project-name-row">
                  <strong>{{ project.name }}</strong>
                  <span>{{ copy.downloads.versionCount(project.version_count) }}</span>
                </span>
                <span class="project-description">{{ project.description || copy.downloads.noProjectDescription }}</span>
              </span>
              <ChevronDown
                :size="20"
                class="project-chevron"
                :class="{ 'is-expanded': expandedProjectIds.has(project.id) }"
                aria-hidden="true"
              />
            </button>

            <div v-if="expandedProjectIds.has(project.id)" class="version-list">
              <div v-if="!project.versions.length" class="empty-version-state">{{ copy.downloads.noVersions }}</div>
              <div v-for="resourceVersion in project.versions" :key="resourceVersion.id" class="version-row">
                <div class="version-marker"><Package :size="18" aria-hidden="true" /></div>
                <div class="version-main">
                  <div class="version-title-row">
                    <strong>v{{ resourceVersion.version }}</strong>
                    <span>{{ resourceVersion.filename }}</span>
                  </div>
                  <p>{{ resourceVersion.version_notes || copy.downloads.noVersionNotes }}</p>
                  <div class="version-meta">
                    <span>{{ formatBytes(resourceVersion.file_size) }}</span>
                    <span>{{ formatDate(resourceVersion.updated_at || resourceVersion.created_at) }}</span>
                  </div>
                </div>
                <div class="version-actions" @click.stop>
                  <button
                    class="more-button"
                    type="button"
                    :aria-label="copy.downloads.manageVersion(resourceVersion.version)"
                    :aria-expanded="openMenuVersionId === resourceVersion.id"
                    @click.stop="toggleVersionMenu(resourceVersion.id)"
                  >
                    <MoreHorizontal :size="20" aria-hidden="true" />
                  </button>
                  <div v-if="openMenuVersionId === resourceVersion.id" class="version-menu" role="menu" @click.stop>
                    <a :href="versionDownloadUrl(resourceVersion.id)" role="menuitem" @click="closeVersionMenu">
                      <Download :size="16" aria-hidden="true" />
                      {{ copy.downloads.downloadFile }}
                    </a>
                    <button type="button" role="menuitem" @click="openEditForm(resourceVersion)">
                      <Pencil :size="16" aria-hidden="true" />
                      {{ copy.downloads.editVersion }}
                    </button>
                    <button class="is-danger" type="button" role="menuitem" @click="deleteVersion(resourceVersion)">
                      <Trash2 :size="16" aria-hidden="true" />
                      {{ copy.downloads.deleteVersion }}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </article>
        </div>
      </section>

      <div v-if="isFormOpen" class="form-backdrop" role="presentation" @mousedown.self="closeForm">
        <section class="resource-form-dialog" role="dialog" aria-modal="true" :aria-labelledby="formMode === 'upload' ? 'upload-form-title' : 'edit-form-title'">
          <header class="form-dialog-header">
            <div>
              <p class="eyebrow">{{ formMode === 'upload' ? copy.downloads.newVersionEyebrow : copy.downloads.editVersionEyebrow }}</p>
              <h2 :id="formMode === 'upload' ? 'upload-form-title' : 'edit-form-title'">
                {{ formMode === 'upload' ? copy.downloads.uploadTitle : copy.downloads.editTitle }}
              </h2>
            </div>
            <button class="dialog-close-button" type="button" :aria-label="copy.downloads.closeForm" @click="closeForm">
              <X :size="20" aria-hidden="true" />
            </button>
          </header>

          <form class="resource-form" @submit.prevent="submitForm">
            <template v-if="formMode === 'upload'">
              <label class="form-field">
                <span>{{ copy.downloads.projectName }} <em>*</em></span>
                <input
                  v-model="form.projectName"
                  list="resource-project-options"
                  maxlength="120"
                  :placeholder="copy.downloads.projectNamePlaceholder"
                  autocomplete="off"
                  required
                  @input="matchExistingProject"
                />
                <datalist id="resource-project-options">
                  <option v-for="project in projects" :key="project.id" :value="project.name" />
                </datalist>
                <small>{{ copy.downloads.projectNameHelp }}</small>
              </label>

              <label class="form-field">
                <span>{{ copy.downloads.projectDescription }}</span>
                <textarea v-model="form.projectDescription" maxlength="2000" rows="3" :placeholder="copy.downloads.projectDescriptionPlaceholder"></textarea>
              </label>
            </template>

            <div class="form-grid">
              <label class="form-field">
                <span>{{ copy.downloads.version }} <em>*</em></span>
                <input v-model="form.version" maxlength="80" :placeholder="copy.downloads.versionPlaceholder" required />
              </label>
              <label v-if="formMode === 'upload'" class="form-field">
                <span>{{ copy.downloads.selectFile }} <em>*</em></span>
                <input ref="formFileInput" class="native-file-input" type="file" required @change="selectFormFile" />
              </label>
            </div>

            <label class="form-field">
              <span>{{ copy.downloads.versionNotes }}</span>
              <textarea v-model="form.versionNotes" maxlength="4000" rows="4" :placeholder="copy.downloads.versionNotesPlaceholder"></textarea>
            </label>

            <div v-if="formMode === 'upload' && selectedFile" class="selected-file-card">
              <FileArchive :size="20" aria-hidden="true" />
              <div>
                <strong>{{ selectedFile.name }}</strong>
                <span>{{ formatBytes(selectedFile.size) }}</span>
              </div>
              <button type="button" :aria-label="copy.downloads.removeSelectedFile" @click="clearSelectedFile"><X :size="16" /></button>
            </div>

            <p v-if="formError" class="form-error" role="alert">{{ formError }}</p>

            <div v-if="isSubmitting" class="form-upload-progress">
              <span><i :style="{ width: `${uploadProgress}%` }"></i></span>
              <small>{{ formMode === 'upload' ? copy.downloads.uploading(uploadProgress) : copy.downloads.saving }}</small>
            </div>

            <footer class="form-actions">
              <button class="cancel-button" type="button" :disabled="isSubmitting" @click="closeForm">{{ copy.downloads.cancel }}</button>
              <button class="submit-button" type="submit" :disabled="isSubmitting">
                <Upload v-if="formMode === 'upload'" :size="16" aria-hidden="true" />
                <Save v-else :size="16" aria-hidden="true" />
                {{ isSubmitting ? copy.downloads.processing : formMode === 'upload' ? copy.downloads.uploadAndCreate : copy.downloads.saveChanges }}
              </button>
            </footer>
          </form>
        </section>
      </div>
    </section>

    <template v-else>
      <section class="command-shell">
        <aside class="command-rail" :aria-label="copy.navigationAria">
          <a class="command-brand" href="/" :aria-label="copy.brandAria">
            <img class="command-brand-mark" :src="opentronsMark" alt="" />
            <span>Opentrons Test Engine</span>
          </a>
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
                <RouterLink v-else class="glass-nav" :to="item.href">
                  {{ item.label }}
                </RouterLink>
              </template>
            </section>
          </nav>
        </aside>

        <div class="command-main">
          <header class="command-header command-glass">
            <div>
              <p class="command-kicker">{{ copy.command.live }}</p>
              <h1>{{ copy.command.title }}</h1>
              <p class="command-subtitle">{{ copy.command.subtitle }}</p>
            </div>
            <div class="command-header-actions">
              <time class="command-clock">{{ clockText }}</time>
              <button class="glass-nav is-compact" type="button" :disabled="summaryLoading" @click="loadSummary">
                <RefreshCw :size="14" :class="{ 'is-spinning': summaryLoading }" aria-hidden="true" />
                {{ summaryLoading ? copy.command.refreshing : copy.command.refresh }}
              </button>
              <LocaleSwitcher variant="dark" />
              <AuthUserMenu variant="dark" />
            </div>
          </header>

          <p v-if="summaryError" class="command-notice" role="status">{{ summaryError }}</p>
          <p v-else-if="summary?.generated_at" class="command-updated">
            {{ copy.command.updatedAt }} {{ formatDate(summary.generated_at) }}
          </p>

          <p v-if="!boardGroups.length" class="command-empty">{{ copy.command.noAccess }}</p>

          <section v-for="group in boardGroups" :key="group.id" class="command-group" :aria-labelledby="`board-${group.id}`">
            <div class="command-group-heading">
              <h2 :id="`board-${group.id}`">{{ group.label }}</h2>
            </div>
            <div v-if="group.healthScan || group.riskScan" class="command-scan-row">
              <article v-if="group.healthScan" class="command-board command-health-card">
                <header class="command-board-header">
                  <div class="command-board-title">
                    <span
                      class="command-status-lamp"
                      :class="`is-${group.healthScan.status}`"
                      :title="copy.command.lamps[group.healthScan.status]"
                      :aria-label="copy.command.lamps[group.healthScan.status]"
                      role="img"
                    ></span>
                    <div>
                      <p>{{ copy.command.analysis.systemHealth }}</p>
                      <h3>{{ copy.command.boards.systemHealth }}</h3>
                    </div>
                  </div>
                </header>
                <p class="command-analysis-hint">{{ copy.command.analysis.systemHealthHint }}</p>
                <p v-if="group.healthScan.error" class="command-board-error">{{ group.healthScan.error }}</p>
                <DashboardHealthScan
                  :items="group.healthScan.items"
                  :label="copy.command.boards.systemHealth"
                />
                <div class="command-metric-grid command-health-metrics">
                  <div v-for="metric in group.healthScan.metrics" :key="metric.label" class="command-metric" :class="metric.tone">
                    <span>{{ metric.label }}</span>
                    <strong>{{ metric.value }}</strong>
                  </div>
                </div>
              </article>
              <article v-if="group.riskScan" class="command-board command-health-card command-risk-card">
                <header class="command-board-header">
                  <div class="command-board-title">
                    <span
                      class="command-status-lamp"
                      :class="`is-${group.riskScan.status}`"
                      :title="copy.command.lamps[group.riskScan.status]"
                      :aria-label="copy.command.lamps[group.riskScan.status]"
                      role="img"
                    ></span>
                    <div>
                      <p>{{ copy.command.analysis.systemRisk }}</p>
                      <h3>{{ copy.command.boards.systemRisk }}</h3>
                    </div>
                  </div>
                </header>
                <p class="command-analysis-hint">{{ copy.command.analysis.systemRiskHint }}</p>
                <p v-if="group.riskScan.error" class="command-board-error">{{ group.riskScan.error }}</p>
                <DashboardRiskScan
                  :overall="group.riskScan.overall"
                  :level="group.riskScan.level"
                  :levels="group.riskScan.levels"
                  :factors="group.riskScan.factors"
                  :label="copy.command.boards.systemRisk"
                />
                <div class="command-metric-grid command-health-metrics">
                  <div v-for="metric in group.riskScan.metrics" :key="metric.label" class="command-metric" :class="metric.tone">
                    <span>{{ metric.label }}</span>
                    <strong>{{ metric.value }}</strong>
                  </div>
                </div>
              </article>
            </div>
            <div v-if="group.analysis?.length" class="command-analysis">
              <article v-for="panel in group.analysis" :key="panel.id" class="command-board command-analysis-card">
                <header class="command-board-header">
                  <div>
                    <p>{{ panel.kicker }}</p>
                    <h3>{{ panel.title }}</h3>
                  </div>
                </header>
                <p class="command-analysis-hint">{{ panel.hint }}</p>
                <DashboardBoardChart :spec="panel.chart" :label="panel.title" />
              </article>
            </div>
            <div v-if="group.boards.length" class="command-board-grid">
              <article v-for="board in group.boards" :key="board.id" class="command-board" :data-board="board.id">
                <header class="command-board-header">
                  <div class="command-board-title">
                    <span
                      class="command-status-lamp"
                      :class="`is-${board.status}`"
                      :title="copy.command.lamps[board.status]"
                      :aria-label="copy.command.lamps[board.status]"
                      role="img"
                    ></span>
                    <h3>{{ board.title }}</h3>
                  </div>
                  <a class="command-board-link" :href="board.href" :aria-label="copy.dashboard.openModule(board.title)">
                    <ExternalLink :size="16" aria-hidden="true" />
                  </a>
                </header>
                <p v-if="board.error" class="command-board-error">{{ board.error }}</p>
                <div v-if="board.charts?.length" class="command-board-charts">
                  <DashboardBoardChart
                    v-for="(chart, index) in board.charts"
                    :key="`${board.id}-${chart.kind}-${index}`"
                    :spec="chart"
                    :label="board.title"
                  />
                </div>
                <div v-if="board.metrics.length" class="command-metric-grid">
                  <div v-for="metric in board.metrics" :key="metric.label" class="command-metric" :class="metric.tone">
                    <span>{{ metric.label }}</span>
                    <strong>{{ metric.value }}</strong>
                  </div>
                </div>
                <ul v-if="board.rows?.length" class="command-version-list">
                  <li v-for="row in board.rows" :key="row.label" :class="row.tone">
                    <span>
                      <i v-if="row.color" class="command-row-swatch" :style="{ background: row.color }"></i>
                      {{ row.label }}
                    </span>
                    <b>{{ row.value }}</b>
                  </li>
                </ul>
              </article>
            </div>
          </section>

          <section class="command-developer" aria-labelledby="developer-title">
            <div class="command-group-heading">
              <h2 id="developer-title">{{ copy.dashboard.developerTitle }}</h2>
            </div>
            <div class="command-developer-row">
              <div>
                <strong>{{ copy.simulatingLabel }}</strong>
                <p v-if="simulatingHint" role="status">{{ simulatingHint }}</p>
              </div>
              <button
                class="simulating-toggle"
                :class="{ 'is-on': simulatingEnabled }"
                type="button"
                role="switch"
                :aria-checked="simulatingEnabled"
                :aria-label="copy.simulatingLabel"
                :title="simulatingHint || copy.simulatingLabel"
                :disabled="simulatingSaving"
                @click="toggleSimulating"
              >
                <span class="simulating-toggle-track" aria-hidden="true"><i></i></span>
                <span>{{ simulatingEnabled ? copy.simulatingOn : copy.simulatingOff }}</span>
              </button>
            </div>
            <div class="command-developer-row">
              <div>
                <strong>{{ copy.dashboard.currentVersion }}</strong>
                <p>{{ copy.dashboard.lastUpdated }}：{{ formatAppVersionDate(appVersion.updated_at) }}</p>
              </div>
              <div class="developer-version-value" :aria-label="copy.dashboard.currentVersion">
                <strong>{{ appVersion.version }}</strong>
                <code v-if="appVersion.commit">{{ appVersion.commit }}</code>
              </div>
            </div>
          </section>
        </div>
      </section>
    </template>
  </main>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { RouterLink } from 'vue-router'
import {
  ChevronDown,
  CircleAlert,
  Download,
  ExternalLink,
  FileArchive,
  Folder,
  FolderKanban,
  FolderPlus,
  MoreHorizontal,
  Package,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  Upload,
  Wrench,
  X,
} from '@lucide/vue'
import DashboardBoardChart from '@/components/DashboardBoardChart.vue'
import DashboardHealthScan from '@/components/DashboardHealthScan.vue'
import DashboardRiskScan from '@/components/DashboardRiskScan.vue'
import FlexRobotMark from '@/components/FlexRobotMark.vue'
import opentronsMark from '@/assets/dashboard/opentrons-mark.svg'
import opentronsMarkDark from '@/assets/dashboard/opentrons-mark-dark.svg'
import AuthUserMenu from '@/components/AuthUserMenu.vue'
import LocaleSwitcher from '@/components/LocaleSwitcher.vue'
import { hasModule } from '@/scripts/access/permissions'
import { useAuthStore } from '@/scripts/stores/auth'
import { useCommandNav } from '@/scripts/dashboard/commandNav'
import { settingsApi } from '@/scripts/api'
import { dashboardApi, type DashboardSummary } from '@/scripts/api/dashboard'
import { resolveBoardLamp, type BoardLamp } from '@/scripts/dashboard/boardStatus'
import {
  BOARD_COLORS,
  chartNumber,
  clampPercent,
  versionBarColor,
  type BoardChartSpec,
  type BoardTone,
} from '@/scripts/dashboard/boardCharts'
import {
  authenticatedFetch,
  csrfToken,
  redirectToLogin,
  refreshSession,
} from '@/scripts/api/http'
import { useAppLocale } from '@/i18n'
import '@/styles/dashboard/dashboard.css'
import '@/styles/dashboard/command-dashboard.css'

const props = withDefaults(defineProps<{ mode?: 'dashboard' | 'downloads' }>(), {
  mode: 'dashboard',
})

const { locale } = useAppLocale()
const authStore = useAuthStore()
const { copy, navGroups } = useCommandNav()
const canShowProductLine = computed(() => hasModule(authStore.permissions, authStore.user?.role, 'product_line_tests'))
const canShowVersions = computed(() => hasModule(authStore.permissions, authStore.user?.role, 'versions'))
const canShowEngineeringChanges = computed(() => hasModule(authStore.permissions, authStore.user?.role, 'engineering_changes'))
const canShowOnlineTools = computed(() => hasModule(authStore.permissions, authStore.user?.role, 'online_tools'))

const simulatingEnabled = ref(false)
const summary = ref<DashboardSummary | null>(null)
const summaryLoading = ref(false)
const summaryError = ref('')
const now = ref(new Date())
let clockTimer = 0
let summaryTimer = 0

const clockText = computed(() => new Intl.DateTimeFormat(locale.value, {
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
}).format(now.value))
const simulatingSaving = ref(false)
const simulatingHint = ref('')
const appVersion = reactive<AppVersion>({ version: 'N/A', updated_at: null, commit: null })

function persistenceHint(status: { simulating: boolean; sqlite_fallback?: boolean }): string {
  if (status.simulating) return copy.value.simulatingEnabled
  if (status.sqlite_fallback) return copy.value.sqliteFallbackEnabled
  return copy.value.simulatingDisabled
}

async function loadSimulatingStatus(): Promise<void> {
  try {
    const { data } = await settingsApi.getSimulatingStatus()
    simulatingEnabled.value = data.simulating
    simulatingHint.value = persistenceHint(data)
  } catch {
    // Keep the default off state when the API is unavailable.
  }
}

async function toggleSimulating(): Promise<void> {
  if (simulatingSaving.value) return
  const nextValue = !simulatingEnabled.value
  simulatingSaving.value = true
  try {
    const { data } = await settingsApi.updateSimulatingStatus(nextValue)
    simulatingEnabled.value = data.simulating
    simulatingHint.value = persistenceHint(data)
  } catch (error) {
    simulatingHint.value = error instanceof Error ? error.message : copy.value.simulatingUpdateFailed
  } finally {
    simulatingSaving.value = false
  }
}

async function loadAppVersion(): Promise<void> {
  try {
    const response = await authenticatedFetch(`${apiBaseUrl}/system/version`, { cache: 'no-store' })
    if (!response.ok) return
    const payload = await response.json() as Partial<AppVersion>
    appVersion.version = String(payload.version || 'N/A')
    appVersion.updated_at = payload.updated_at || null
    appVersion.commit = payload.commit || null
  } catch {
    // Version metadata is informative and must not block the dashboard.
  }
}

interface ResourceVersion {
  id: string
  project_id: string
  version: string
  version_notes: string
  filename: string
  file_size: number
  content_type: string
  created_at: string
  updated_at: string
  download_url: string
}

interface ResourceProject {
  id: string
  name: string
  description: string
  created_at: string
  updated_at: string
  version_count: number
  versions: ResourceVersion[]
}

interface AppVersion {
  version: string
  updated_at: string | null
  commit: string | null
}

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '')

const projects = ref<ResourceProject[]>([])
const expandedProjectIds = ref(new Set<string>())
const openMenuVersionId = ref('')
type NavigationMenu = '' | 'product-tests' | 'version-management' | 'engineering-changes' | 'online-tools'
const openNavigationMenu = ref<NavigationMenu>('')
const isLoading = ref(false)
const isFormOpen = ref(false)
const isSubmitting = ref(false)
const formMode = ref<'upload' | 'edit'>('upload')
const editingVersionId = ref('')
const selectedFile = ref<File | null>(null)
const formFileInput = ref<HTMLInputElement | null>(null)
const uploadProgress = ref(0)
const loadError = ref('')
const formError = ref('')
const notice = reactive<{ message: string; type: 'success' | 'error' }>({ message: '', type: 'success' })
const form = reactive({
  projectId: '',
  projectName: '',
  projectDescription: '',
  version: '',
  versionNotes: '',
})

const isDownloadsView = computed(() => props.mode === 'downloads')

function handleWindowClick(): void {
  closeVersionMenu()
  closeNavigationMenu()
}

function handleKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (isFormOpen.value) closeForm()
  else {
    closeVersionMenu()
    closeNavigationMenu()
  }
}

function toggleNavigationMenu(menu: Exclude<NavigationMenu, ''>): void {
  openNavigationMenu.value = openNavigationMenu.value === menu ? '' : menu
}

function closeNavigationMenu(): void {
  openNavigationMenu.value = ''
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const unitIndex = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / 1024 ** unitIndex
  return `${value >= 10 || unitIndex === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[unitIndex]}`
}

function formatDate(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat(locale.value, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function formatAppVersionDate(value: string | null): string {
  return value ? formatDate(value) : 'N/A'
}

async function parseError(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: string; message?: string }
    return payload.detail || payload.message || copy.value.downloads.requestFailed(response.status)
  } catch {
    return copy.value.downloads.requestFailed(response.status)
  }
}

async function loadProjects(): Promise<void> {
  if (!isDownloadsView.value || isLoading.value) return
  isLoading.value = true
  loadError.value = ''
  try {
    const response = await authenticatedFetch(`${apiBaseUrl}/file-resources/projects`, { cache: 'no-store' })
    if (!response.ok) throw new Error(await parseError(response))
    const payload = (await response.json()) as { projects: ResourceProject[] }
    projects.value = Array.isArray(payload.projects) ? payload.projects : []
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : copy.value.downloads.unknownServerError
  } finally {
    isLoading.value = false
  }
}

function toggleProject(projectId: string): void {
  if (expandedProjectIds.value.has(projectId)) expandedProjectIds.value.delete(projectId)
  else expandedProjectIds.value.add(projectId)
}

function toggleVersionMenu(versionId: string): void {
  openMenuVersionId.value = openMenuVersionId.value === versionId ? '' : versionId
}

function closeVersionMenu(): void {
  openMenuVersionId.value = ''
}

function resetForm(): void {
  form.projectId = ''
  form.projectName = ''
  form.projectDescription = ''
  form.version = ''
  form.versionNotes = ''
  selectedFile.value = null
  editingVersionId.value = ''
  formError.value = ''
  uploadProgress.value = 0
  if (formFileInput.value) formFileInput.value.value = ''
}

function openUploadForm(): void {
  resetForm()
  formMode.value = 'upload'
  isFormOpen.value = true
}

function openEditForm(resourceVersion: ResourceVersion): void {
  closeVersionMenu()
  resetForm()
  formMode.value = 'edit'
  editingVersionId.value = resourceVersion.id
  form.version = resourceVersion.version
  form.versionNotes = resourceVersion.version_notes
  isFormOpen.value = true
}

function closeForm(): void {
  if (isSubmitting.value) return
  isFormOpen.value = false
  resetForm()
}

function matchExistingProject(): void {
  const match = projects.value.find((project) => project.name.trim().toLocaleLowerCase() === form.projectName.trim().toLocaleLowerCase())
  form.projectId = match?.id || ''
  if (match) form.projectDescription = match.description
}

function selectFormFile(event: Event): void {
  selectedFile.value = (event.target as HTMLInputElement).files?.[0] || null
}

function clearSelectedFile(): void {
  selectedFile.value = null
  if (formFileInput.value) formFileInput.value.value = ''
}

function versionDownloadUrl(versionId: string): string {
  return `${apiBaseUrl}/file-resources/versions/${encodeURIComponent(versionId)}/download`
}

async function submitForm(): Promise<void> {
  formError.value = ''
  if (!form.version.trim()) {
    formError.value = copy.value.downloads.versionRequired
    return
  }
  if (formMode.value === 'upload') {
    if (!form.projectName.trim()) {
      formError.value = copy.value.downloads.projectRequired
      return
    }
    if (!selectedFile.value) {
      formError.value = copy.value.downloads.fileRequired
      return
    }
    await createVersion()
  } else {
    await updateVersion()
  }
}

async function createVersion(): Promise<void> {
  if (!selectedFile.value) return
  isSubmitting.value = true
  uploadProgress.value = 0
  const body = new FormData()
  if (form.projectId) body.append('project_id', form.projectId)
  body.append('project_name', form.projectName.trim())
  body.append('project_description', form.projectDescription.trim())
  body.append('version', form.version.trim())
  body.append('version_notes', form.versionNotes.trim())
  body.append('file', selectedFile.value)

  try {
    const created = await uploadFormData(`${apiBaseUrl}/file-resources/versions`, body)
    const projectId = created.version?.project_id || form.projectId
    isFormOpen.value = false
    notice.type = 'success'
    notice.message = copy.value.downloads.uploadSucceeded(form.version.trim())
    resetForm()
    await loadProjects()
    if (projectId) expandedProjectIds.value.add(projectId)
  } catch (error) {
    formError.value = error instanceof Error ? error.message : copy.value.downloads.uploadFailed
  } finally {
    isSubmitting.value = false
  }
}

function uploadFormData(url: string, body: FormData, allowRetry = true): Promise<{ version?: ResourceVersion }> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest()
    request.open('POST', url)
    request.withCredentials = true
    const token = csrfToken()
    if (token) request.setRequestHeader('X-CSRF-Token', token)
    request.upload.addEventListener('progress', (event) => {
      if (event.lengthComputable) uploadProgress.value = Math.min(99, Math.round((event.loaded / event.total) * 100))
    })
    request.addEventListener('load', () => {
      let payload: { detail?: string; version?: ResourceVersion } = {}
      try {
        payload = JSON.parse(request.responseText) as typeof payload
      } catch {
        payload = {}
      }
      if (request.status === 401 && allowRetry) {
        void refreshSession()
          .then(() => uploadFormData(url, body, false))
          .then(resolve)
          .catch((error) => {
            redirectToLogin()
            reject(error)
          })
      } else if (request.status >= 200 && request.status < 300) {
        uploadProgress.value = 100
        resolve(payload)
      } else reject(new Error(payload.detail || copy.value.downloads.uploadRequestFailed(request.status)))
    })
    request.addEventListener('error', () => reject(new Error(copy.value.downloads.resourceServiceUnavailable)))
    request.send(body)
  })
}

async function updateVersion(): Promise<void> {
  isSubmitting.value = true
  try {
    const response = await authenticatedFetch(`${apiBaseUrl}/file-resources/versions/${encodeURIComponent(editingVersionId.value)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version: form.version.trim(), version_notes: form.versionNotes.trim() }),
    })
    if (!response.ok) throw new Error(await parseError(response))
    isFormOpen.value = false
    notice.type = 'success'
    notice.message = copy.value.downloads.updateSucceeded
    resetForm()
    await loadProjects()
  } catch (error) {
    formError.value = error instanceof Error ? error.message : copy.value.downloads.updateFailed
  } finally {
    isSubmitting.value = false
  }
}

async function deleteVersion(resourceVersion: ResourceVersion): Promise<void> {
  closeVersionMenu()
  if (!window.confirm(copy.value.downloads.deleteConfirmation(resourceVersion.version))) return
  try {
    const response = await authenticatedFetch(`${apiBaseUrl}/file-resources/versions/${encodeURIComponent(resourceVersion.id)}`, {
      method: 'DELETE',
    })
    if (!response.ok) throw new Error(await parseError(response))
    notice.type = 'success'
    notice.message = copy.value.downloads.deleteSucceeded(resourceVersion.version)
    await loadProjects()
  } catch (error) {
    notice.type = 'error'
    notice.message = error instanceof Error ? error.message : copy.value.downloads.deleteFailed
  }
}

async function loadSummary(): Promise<void> {
  if (isDownloadsView.value || summaryLoading.value) return
  summaryLoading.value = true
  summaryError.value = ''
  try {
    const { data } = await dashboardApi.summary()
    summary.value = data
  } catch (error) {
    summaryError.value = error instanceof Error ? error.message : copy.value.command.loadFailed
  } finally {
    summaryLoading.value = false
  }
}

onMounted(() => {
  window.addEventListener('click', handleWindowClick)
  window.addEventListener('keydown', handleKeydown)
  void loadSimulatingStatus()
  if (!isDownloadsView.value) {
    void loadAppVersion()
    void loadSummary()
    clockTimer = window.setInterval(() => {
      now.value = new Date()
    }, 1000)
    summaryTimer = window.setInterval(() => {
      void loadSummary()
    }, 30000)
  }
  if (isDownloadsView.value) void loadProjects()
})

onBeforeUnmount(() => {
  window.removeEventListener('click', handleWindowClick)
  window.removeEventListener('keydown', handleKeydown)
  window.clearInterval(clockTimer)
  window.clearInterval(summaryTimer)
})

type BoardMetric = { label: string; value: string; tone?: BoardTone }
type BoardRow = { label: string; value: string; tone?: BoardTone; color?: string }
type BoardCard = {
  id: string
  title: string
  href: string
  error?: string
  status: BoardLamp
  charts?: BoardChartSpec[]
  metrics: BoardMetric[]
  rows?: BoardRow[]
}
type BoardAnalysis = {
  id: string
  kicker: string
  title: string
  hint: string
  chart: BoardChartSpec
}
type HealthScanItem = { name: string; axis: string; value: number; color: string }

function lampFor(error?: string | null, warn = false): BoardLamp {
  return resolveBoardLamp({
    loading: summaryLoading.value,
    summaryReady: Boolean(summary.value),
    summaryError: summaryError.value,
    error,
    warn,
  })
}

function formatCount(value: number | null | undefined): string {
  return Number.isFinite(value) ? String(value) : copy.value.command.unavailable
}

function formatRate(value: number | null | undefined): string {
  return Number.isFinite(value) ? `${value}%` : copy.value.command.unavailable
}

function formatTokens(value: number | null | undefined): string {
  if (!Number.isFinite(value)) return copy.value.command.unavailable
  return new Intl.NumberFormat(locale.value, { maximumFractionDigits: 1 }).format(value as number)
}

function quotaPercent(remaining: number | null | undefined, quota: number | null | undefined): number {
  const total = chartNumber(quota)
  if (total <= 0) return 0
  return clampPercent((chartNumber(remaining) / total) * 100)
}

function boardError(value?: string | null): string | undefined {
  if (!value) return undefined
  if (value === 'not_configured') return copy.value.command.tokenNotConfigured
  return value
}

function leftoverMetrics(metrics: BoardMetric[], coveredLabels: string[]): BoardMetric[] {
  const covered = new Set(coveredLabels)
  return metrics.filter((item) => !covered.has(item.label))
}

const boardGroups = computed(() => {
  const data = summary.value
  const metrics = copy.value.command.metrics
  const groups: Array<{
    id: string
    label: string
    boards: BoardCard[]
    analysis?: BoardAnalysis[]
    healthScan?: {
      items: HealthScanItem[]
      metrics: BoardMetric[]
      error?: string
      status: BoardLamp
    }
    riskScan?: {
      overall: number
      level: string
      levels: Array<{ id: string; share: number }>
      factors: Array<{ id: string; name: string; score: number; level: string }>
      metrics: BoardMetric[]
      error?: string
      status: BoardLamp
    }
  }> = []

  const health = data?.system_health
  const healthCopy = copy.value.command.healthFunctions
  const healthAxes = copy.value.command.healthAxes
  const healthNames: Record<string, string> = {
    system: healthCopy.system,
    database: healthCopy.database,
    uploads: healthCopy.uploads,
    devices: healthCopy.devices,
    versions: healthCopy.versions,
    engineering: healthCopy.engineering,
  }
  const healthAxisNames: Record<string, string> = {
    system: healthAxes.system,
    database: healthAxes.database,
    uploads: healthAxes.uploads,
    devices: healthAxes.devices,
    versions: healthAxes.versions,
    engineering: healthAxes.engineering,
  }
  const healthFunctions = health?.functions?.length
    ? health.functions
    : Object.keys(healthNames).map((id) => ({ id, resource_share: 0 }))
  groups.push({
    id: 'system',
    label: copy.value.command.groups.system,
    healthScan: {
      items: healthFunctions.map((item, index) => ({
        name: healthNames[item.id] || item.id,
        axis: healthAxisNames[item.id] || healthNames[item.id] || item.id,
        value: chartNumber(item.resource_share),
        color: versionBarColor(index),
      })),
      metrics: [
        { label: copy.value.command.metrics.healthyFunctions, value: `${formatCount(health?.healthy)}/${formatCount(health?.total)}`, tone: health?.status === 'ok' ? 'ok' : health?.status === 'warn' ? 'warn' : 'alert' },
        { label: copy.value.command.metrics.cpuUsage, value: Number.isFinite(health?.cpu_percent) ? `${health?.cpu_percent}%` : copy.value.command.unavailable, tone: 'info' },
        { label: copy.value.command.metrics.memoryUsage, value: Number.isFinite(health?.memory_mb) ? `${health?.memory_mb} MB` : copy.value.command.unavailable, tone: 'info' },
      ],
      error: boardError(health?.error),
      status: lampFor(health?.error || (health?.status === 'error' ? 'error' : ''), health?.status === 'warn'),
    },
    boards: [],
  })

  const risk = data?.system_risk
  const riskCopy = copy.value.command.riskFactors
  const riskNames: Record<string, string> = {
    account: riskCopy.account,
    usage: riskCopy.usage,
    cpu: riskCopy.cpu,
    memory: riskCopy.memory,
    network: riskCopy.network,
    devices: riskCopy.devices,
    database: riskCopy.database,
    storage: riskCopy.storage,
    integrations: riskCopy.integrations,
  }
  let riskStatus: BoardLamp = lampFor()
  if (risk?.error) riskStatus = lampFor(risk.error)
  else if (risk?.status === 'error') riskStatus = 'error'
  else if (risk?.status === 'warn') riskStatus = 'warn'
  groups[0].riskScan = {
    overall: chartNumber(risk?.overall),
    level: risk?.level || 'L',
    levels: (risk?.levels?.length
      ? risk.levels
      : [
          { id: 'L', share: 0 },
          { id: 'M', share: 0 },
          { id: 'H', share: 0 },
          { id: 'C', share: 0 },
        ]
    ).map((item) => ({
      id: item.id,
      share: chartNumber(item.share),
    })),
    factors: (risk?.factors || []).map((item) => ({
      id: item.id,
      name: riskNames[item.id] || item.id,
      score: chartNumber(item.score),
      level: item.level || 'L',
    })),
    metrics: [
      { label: copy.value.command.riskFactors.cpu, value: Number.isFinite(risk?.cpu_percent) ? `${risk?.cpu_percent}%` : copy.value.command.unavailable, tone: 'info' },
      { label: copy.value.command.riskFactors.memory, value: Number.isFinite(risk?.memory_percent) ? `${risk?.memory_percent}%` : copy.value.command.unavailable, tone: 'info' },
      { label: copy.value.command.riskFactors.network, value: Number.isFinite(risk?.latency_ms) ? `${risk?.latency_ms} ms` : copy.value.command.unavailable, tone: 'info' },
    ],
    error: boardError(risk?.error),
    status: riskStatus,
  }

  if (canShowProductLine.value) {
    const uploads = data?.uploads
    const devices = data?.devices
    const software = data?.software
    const trend = uploads?.product_trend
    const trendProducts = trend?.products || []
    const analysisCopy = copy.value.command.analysis
    const productName = (model: string) => (model === '__other__' ? analysisCopy.otherProducts : model)
    groups.push({
      id: 'testing',
      label: copy.value.command.groups.testing,
      analysis: [
        {
          id: 'upload-share',
          kicker: analysisCopy.lastMonth,
          title: analysisCopy.uploadShare,
          hint: trendProducts.length ? analysisCopy.uploadShareHint : analysisCopy.noUploadTrend,
          chart: {
            kind: 'lines',
            labels: trend?.days?.length ? trend.days : [],
            series: trendProducts.map((item, index) => ({
              name: productName(item.model),
              color: versionBarColor(index),
              values: item.daily_share,
              share: item.share,
            })),
          },
        },
        {
          id: 'upload-volume',
          kicker: analysisCopy.lastMonth,
          title: analysisCopy.uploadVolume,
          hint: trendProducts.length ? analysisCopy.uploadVolumeHint : analysisCopy.noUploadTrend,
          chart: {
            kind: 'columns',
            items: trendProducts.map((item, index) => ({
              name: productName(item.model),
              value: chartNumber(item.total),
              color: versionBarColor(index),
            })),
          },
        },
      ],
      boards: [
        {
          id: 'uploads',
          title: copy.value.command.boards.uploads,
          href: '/data/uploads',
          error: boardError(uploads?.error),
          status: lampFor(uploads?.error),
          charts: [
            {
              kind: 'donut',
              center: formatCount(uploads?.total),
              slices: [
                { name: metrics.success, value: chartNumber(uploads?.success), color: BOARD_COLORS.ok },
                { name: metrics.failed, value: chartNumber(uploads?.failed), color: BOARD_COLORS.alert },
                { name: metrics.running, value: chartNumber(uploads?.running), color: BOARD_COLORS.warn },
              ],
            },
            {
              kind: 'gauges',
              items: [
                { name: metrics.successRate, value: clampPercent(uploads?.success_rate), color: BOARD_COLORS.ok },
                { name: metrics.todaySuccessRate, value: clampPercent(uploads?.today_success_rate), color: BOARD_COLORS.info },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.total, value: formatCount(uploads?.total), tone: 'info' },
            { label: metrics.success, value: formatCount(uploads?.success), tone: 'ok' },
            { label: metrics.failed, value: formatCount(uploads?.failed), tone: 'alert' },
            { label: metrics.running, value: formatCount(uploads?.running), tone: 'warn' },
            { label: metrics.todayTotal, value: formatCount(uploads?.today_total), tone: 'info' },
            { label: metrics.todaySuccess, value: formatCount(uploads?.today_success), tone: 'ok' },
            { label: metrics.todayFailed, value: formatCount(uploads?.today_failed), tone: 'alert' },
            { label: metrics.successRate, value: formatRate(uploads?.success_rate), tone: 'ok' },
          ], [metrics.total, metrics.success, metrics.failed, metrics.running, metrics.successRate]),
        },
        {
          id: 'devices',
          title: copy.value.command.boards.devices,
          href: '/devices',
          error: boardError(devices?.error),
          status: lampFor(devices?.error, (devices?.abnormal || 0) > 0),
          charts: [
            {
              kind: 'donut',
              center: formatCount(devices?.total),
              slices: [
                { name: metrics.online, value: chartNumber(devices?.online), color: BOARD_COLORS.ok },
                { name: metrics.offline, value: chartNumber(devices?.offline), color: BOARD_COLORS.warn },
                { name: metrics.abnormal, value: chartNumber(devices?.abnormal), color: BOARD_COLORS.alert },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.online, value: formatCount(devices?.online), tone: 'ok' },
            { label: metrics.offline, value: formatCount(devices?.offline), tone: 'warn' },
            { label: metrics.abnormal, value: formatCount(devices?.abnormal), tone: 'alert' },
            { label: metrics.totalDevices, value: formatCount(devices?.total), tone: 'info' },
          ], [metrics.online, metrics.offline, metrics.abnormal, metrics.totalDevices]),
        },
        {
          id: 'software',
          title: copy.value.command.boards.software,
          href: '/devices/software',
          error: boardError(software?.error),
          status: lampFor(software?.error, (software?.failed_jobs || 0) > 0),
          charts: [
            ...((software?.versions || []).length
              ? [{
                kind: 'bars' as const,
                items: (software?.versions || []).map((item, index) => ({
                  name: item.version,
                  value: chartNumber(item.count),
                  color: versionBarColor(index),
                })),
              }]
              : []),
            {
              kind: 'bars',
              items: [
                { name: metrics.activeJobs, value: chartNumber(software?.active_jobs), color: BOARD_COLORS.warn },
                { name: metrics.failedJobs, value: chartNumber(software?.failed_jobs), color: BOARD_COLORS.alert },
                { name: metrics.enabledSchedules, value: chartNumber(software?.enabled_schedules), color: BOARD_COLORS.info },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.online, value: formatCount(software?.online), tone: 'ok' },
            { label: metrics.activeJobs, value: formatCount(software?.active_jobs), tone: 'warn' },
            { label: metrics.failedJobs, value: formatCount(software?.failed_jobs), tone: 'alert' },
            { label: metrics.enabledSchedules, value: formatCount(software?.enabled_schedules), tone: 'info' },
          ], [metrics.activeJobs, metrics.failedJobs, metrics.enabledSchedules]),
          rows: (software?.versions || []).length
            ? undefined
            : [{ label: copy.value.command.noSoftwareVersions, value: '0', color: BOARD_COLORS.muted }],
        },
      ],
    })
  }

  if (canShowVersions.value) {
    const bom = data?.bom
    const testVersions = data?.test_versions
    groups.push({
      id: 'versions',
      label: copy.value.command.groups.versions,
      boards: [
        {
          id: 'bom',
          title: copy.value.command.boards.bom,
          href: '/versions',
          error: boardError(bom?.error),
          status: lampFor(bom?.error),
          charts: [
            {
              kind: 'donut',
              center: formatCount(bom?.checks),
              slices: [
                { name: metrics.bomPassed, value: chartNumber(bom?.passed), color: BOARD_COLORS.ok },
                { name: metrics.bomFailed, value: chartNumber(bom?.failed), color: BOARD_COLORS.alert },
                { name: metrics.bomPending, value: chartNumber(bom?.pending), color: BOARD_COLORS.warn },
                { name: metrics.bomNa, value: chartNumber(bom?.na), color: BOARD_COLORS.muted },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.bomChecks, value: formatCount(bom?.checks), tone: 'info' },
            { label: metrics.bomPassed, value: formatCount(bom?.passed), tone: 'ok' },
            { label: metrics.bomFailed, value: formatCount(bom?.failed), tone: 'alert' },
            { label: metrics.bomPending, value: formatCount(bom?.pending), tone: 'warn' },
            { label: metrics.bomNa, value: formatCount(bom?.na), tone: 'muted' },
            { label: metrics.bomRecords, value: formatCount(bom?.records), tone: 'info' },
            { label: metrics.bomAlerts, value: formatCount(bom?.alerts), tone: 'alert' },
          ], [metrics.bomChecks, metrics.bomPassed, metrics.bomFailed, metrics.bomPending, metrics.bomNa]),
        },
        {
          id: 'test-versions',
          title: copy.value.command.boards.testVersions,
          href: '/test-versions',
          error: boardError(testVersions?.error),
          status: lampFor(testVersions?.error),
          charts: [
            {
              kind: 'bars',
              items: [
                { name: metrics.matchedProducts, value: chartNumber(testVersions?.matched_products), color: BOARD_COLORS.info },
                { name: metrics.comparisonEnabled, value: chartNumber(testVersions?.comparison_enabled), color: BOARD_COLORS.ok },
                { name: metrics.comparisonDisabled, value: chartNumber(testVersions?.comparison_disabled), color: BOARD_COLORS.muted },
                { name: metrics.updated, value: chartNumber(testVersions?.updated), color: BOARD_COLORS.violet },
                { name: metrics.missingCommit, value: chartNumber(testVersions?.missing_commit), color: BOARD_COLORS.alert },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.productsScanned, value: formatCount(testVersions?.products_scanned), tone: 'info' },
            { label: metrics.matchedProducts, value: formatCount(testVersions?.matched_products), tone: 'info' },
            { label: metrics.components, value: formatCount(testVersions?.components), tone: 'info' },
            { label: metrics.comparisonEnabled, value: formatCount(testVersions?.comparison_enabled), tone: 'ok' },
            { label: metrics.comparisonDisabled, value: formatCount(testVersions?.comparison_disabled), tone: 'muted' },
            { label: metrics.updated, value: formatCount(testVersions?.updated), tone: 'ok' },
            { label: metrics.missingCommit, value: formatCount(testVersions?.missing_commit), tone: 'alert' },
            { label: metrics.parentMenus, value: formatCount(testVersions?.parent_menus), tone: 'info' },
          ], [metrics.matchedProducts, metrics.comparisonEnabled, metrics.comparisonDisabled, metrics.updated, metrics.missingCommit]),
        },
      ],
    })
  }

  if (canShowEngineeringChanges.value) {
    const engineering = data?.engineering
    groups.push({
      id: 'engineering',
      label: copy.value.command.groups.engineering,
      boards: [
        {
          id: 'engineering',
          title: copy.value.command.boards.engineering,
          href: '/information/ecn',
          error: boardError(engineering?.error),
          status: lampFor(engineering?.error),
          charts: [
            {
              kind: 'bars',
              items: [
                { name: metrics.scanCount, value: chartNumber(engineering?.scan_count), color: BOARD_COLORS.info },
                { name: metrics.totalAlerts, value: chartNumber(engineering?.total_alerts), color: BOARD_COLORS.alert },
                { name: metrics.pendingAlerts, value: chartNumber(engineering?.pending_alerts), color: BOARD_COLORS.warn },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.scanCount, value: formatCount(engineering?.scan_count), tone: 'info' },
            { label: metrics.totalAlerts, value: formatCount(engineering?.total_alerts), tone: 'alert' },
            { label: metrics.pendingAlerts, value: formatCount(engineering?.pending_alerts), tone: 'warn' },
          ], [metrics.scanCount, metrics.totalAlerts, metrics.pendingAlerts]),
        },
      ],
    })
  }

  if (canShowOnlineTools.value) {
    const tokens = data?.bridge_tokens
    groups.push({
      id: 'tools',
      label: copy.value.command.groups.tools,
      boards: [
        {
          id: 'bridge-tokens',
          title: copy.value.command.boards.bridgeTokens,
          href: '/tools/bridge-gpt-token',
          error: boardError(tokens?.error),
          status: lampFor(
            tokens?.error || (tokens && !tokens.configured ? 'not_configured' : ''),
            Boolean(tokens?.configured && !tokens.live),
          ),
          charts: [
            {
              kind: 'gauges',
              items: [
                {
                  name: metrics.remaining,
                  value: quotaPercent(tokens?.remaining, tokens?.quota),
                  color: BOARD_COLORS.ok,
                },
              ],
            },
            {
              kind: 'bars',
              items: [
                { name: metrics.quota, value: chartNumber(tokens?.quota), color: BOARD_COLORS.info },
                { name: metrics.used, value: chartNumber(tokens?.used), color: BOARD_COLORS.warn },
                { name: metrics.remaining, value: chartNumber(tokens?.remaining), color: BOARD_COLORS.ok },
                { name: metrics.todayUsed, value: chartNumber(tokens?.today_used), color: BOARD_COLORS.violet },
              ],
            },
          ],
          metrics: leftoverMetrics([
            { label: metrics.remaining, value: formatTokens(tokens?.remaining), tone: 'ok' },
            { label: metrics.quota, value: formatTokens(tokens?.quota), tone: 'info' },
            { label: metrics.used, value: formatTokens(tokens?.used), tone: 'warn' },
            { label: metrics.todayUsed, value: formatTokens(tokens?.today_used), tone: 'warn' },
          ], [metrics.remaining, metrics.quota, metrics.used, metrics.todayUsed]),
        },
      ],
    })
  }

  return groups
})
</script>
