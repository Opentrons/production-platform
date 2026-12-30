<template>
  <section class="run-terminal" :class="{ 'is-expanded': isExpanded }">
    <header>
      <template v-if="!deviceTerminal">
        <span>Robot · {{ run?.device_ip || deviceIp || '—' }}</span>
        <code :title="run?.command || command">{{ run?.command || command }}</code>
        <strong v-if="reconnecting">{{ t('testManagement.reconnecting') }}</strong>
        <strong v-else-if="run" :class="run.status">{{ status }}</strong>
      </template>
      <span v-else>SSH</span>
      <el-tooltip
        :content="t(isExpanded ? 'testManagement.restoreTerminal' : 'testManagement.expandTerminal')"
        placement="left"
      >
        <button
          type="button"
          class="terminal-size-button"
          :aria-label="t(isExpanded ? 'testManagement.restoreTerminal' : 'testManagement.expandTerminal')"
          @click="toggleExpanded"
        >
          <Minimize2 v-if="isExpanded" :size="16" aria-hidden="true" />
          <Maximize2 v-else :size="16" aria-hidden="true" />
        </button>
      </el-tooltip>
    </header>
    <div ref="host" class="screen"></div>
  </section>
  <div v-if="isExpanded" class="terminal-backdrop" @click="isExpanded = false"></div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Maximize2, Minimize2 } from '@lucide/vue'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'
import { testCaseService, type TestExecutionRun } from '@/scripts/modules/test_modules/testCaseService'

const props = defineProps<{
  run: TestExecutionRun | null
  deviceIp: string | null
  command: string
  reconnecting: boolean
  deviceTerminal?: boolean
}>()
const { t } = useI18n()
const host = ref<HTMLDivElement>()
const isExpanded = ref(false)
const terminal = new Terminal({
  disableStdin: true,
  cursorBlink: true,
  fontSize: 14,
  fontFamily: 'Menlo, Consolas, monospace',
  scrollback: 20000,
  theme: { background: '#111b29', foreground: '#e1ebf5', cursor: '#58e0c3' }
})
const fit = new FitAddon()
const observer = new ResizeObserver(() => fit.fit())
const status = computed(() => props.run?.status === 'running' && !props.run.terminal_ready
  ? t('testManagement.connecting')
  : t('testManagement.runStatus.' + props.run?.status))
let cursor = 0
let disposed = false
let sending = false
let pending = ''
let writable = false
let lastInputAlertKey = ''

function size() {
  return { cols: Math.min(500, terminal.cols), rows: Math.min(250, terminal.rows) }
}

function sendCommand(command: string) {
  if (!writable) return
  terminal.focus()
  void send(command.replace(/\r\n?|\n/g, '\r') + '\r')
}

function toggleExpanded() {
  isExpanded.value = !isExpanded.value
  void requestAnimationFrame(() => fit.fit())
}

function playInputAlert() {
  try {
    const context = new AudioContext()
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    oscillator.frequency.value = 880
    gain.gain.setValueAtTime(0.0001, context.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.12, context.currentTime + 0.01)
    gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + 0.24)
    oscillator.connect(gain)
    gain.connect(context.destination)
    oscillator.start()
    oscillator.stop(context.currentTime + 0.25)
    window.setTimeout(() => void context.close(), 350)
  } catch {
    // Browsers may block audio until the user has interacted with the page.
  }
}

defineExpose({ size, sendCommand })

function resize() {
  if (!props.run || !writable) return
  void testCaseService.terminalIO(props.run.id, size()).catch(() => {
    if (!disposed && writable) ElMessage.warning(t('testManagement.messages.syncFailed'))
  })
}

async function send(data: string) {
  if (!writable || !props.run) return
  pending += data
  if (sending) return
  sending = true
  try {
    while (pending && writable && !disposed) {
      let length = Math.min(8192, pending.length)
      if (/[\uD800-\uDBFF]/.test(pending[length - 1])) length--
      if (!length) break
      const chunk = pending.slice(0, length)
      pending = pending.slice(length)
      await testCaseService.terminalIO(props.run.id, { data: chunk })
    }
  } catch {
    pending = ''
    if (!disposed) ElMessage.error(t('testManagement.messages.inputFailed'))
  } finally {
    sending = false
  }
}

function render() {
  const run = props.run
  if (!run) return
  if (cursor < run.event_offset) terminal.writeln('[' + t('testManagement.truncated') + ']')
  const events = run.events.slice(Math.max(0, cursor - run.event_offset))
  for (const event of events) {
    if (event.type === 'ssh_output' && event.message) terminal.write(event.message)
    if (event.type === 'waiting_input') {
      const alertKey = `${event.created_at}_${event.node_id || ''}_${event.message || ''}`
      if (alertKey !== lastInputAlertKey) {
        lastInputAlertKey = alertKey
        playInputAlert()
      }
    }
    if (['completed', 'failed', 'stopped', 'timeout', 'error'].includes(event.type)) {
      terminal.writeln('\r\n[' + (event.message || status.value) + ']')
    }
  }
  cursor = run.event_offset + run.events.length
  const enable = run.terminal_ready && !props.reconnecting
  if (enable !== writable) {
    writable = enable
    terminal.options.disableStdin = !enable
    if (enable) {
      resize()
      terminal.focus()
    } else {
      pending = ''
    }
  }
}

onMounted(() => {
  terminal.loadAddon(fit)
  terminal.open(host.value!)
  fit.fit()
  observer.observe(host.value!)
  terminal.onResize(resize)
  terminal.onData(send)
  if (!props.run && !props.deviceTerminal) terminal.writeln(t('testManagement.terminalIdle'))
  render()
})

watch(() => [props.run, props.reconnecting], render)
onBeforeUnmount(() => {
  disposed = true
  isExpanded.value = false
  observer.disconnect()
  terminal.dispose()
})
</script>

<style scoped>
.run-terminal {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto minmax(0, 1fr);
  background: #111b29;
  border-radius: 8px;
  overflow: hidden;
}
.run-terminal.is-expanded {
  position: fixed;
  inset: 5vh 5vw;
  z-index: 3101;
  min-height: 0;
  border: 1px solid #31455e;
  border-radius: 10px;
  box-shadow: 0 24px 80px rgba(4, 12, 24, 0.5);
}
header {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 4px 8px 4px 12px;
  color: #bdcfdf;
  background: #1b2b40;
  font-size: 12px;
  white-space: nowrap;
}
.terminal-size-button {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 28px;
  height: 28px;
  margin-left: auto;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.terminal-size-button:hover,
.terminal-size-button:focus-visible {
  color: #ffffff;
  background: rgba(255, 255, 255, 0.1);
}
code {
  flex: 1;
  text-overflow: ellipsis;
  overflow: hidden;
}
.running, .passed { color: #72e2bf; }
.error, .timeout, .failed { color: #ffa39b; }
.screen {
  min-width: 0;
  min-height: 0;
  margin: 8px 12px;
  overflow: hidden;
}
.terminal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 3100;
  background: rgba(10, 20, 34, 0.58);
  backdrop-filter: blur(2px);
}
</style>
