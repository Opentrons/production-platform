<template>
  <figure class="risk-scan">
    <div class="risk-scan-gauge" role="img" :aria-label="label">
      <svg viewBox="0 0 180 180" aria-hidden="true">
        <circle class="risk-scan-track" cx="90" cy="90" r="68" />
        <circle
          class="risk-scan-arc"
          cx="90"
          cy="90"
          r="68"
          :stroke="toneColor"
          :stroke-dasharray="circumference"
          :stroke-dashoffset="dashOffset"
        />
      </svg>
      <div class="risk-scan-center">
        <span class="risk-scan-icon" :style="{ borderBottomColor: toneColor }" aria-hidden="true"></span>
        <strong>RISK</strong>
        <em :style="{ color: toneColor }">{{ formatPercent(overall) }}</em>
      </div>
    </div>
    <ul class="risk-scan-levels">
      <li v-for="item in levels" :key="item.id">
        <i class="risk-scan-tri" :class="`is-${item.id}`" aria-hidden="true"></i>
        <span>{{ item.id }}</span>
        <em>{{ formatPercent(item.share) }}</em>
      </li>
    </ul>
    <ul class="risk-scan-factors">
      <li v-for="item in factors" :key="item.id">
        <span>{{ item.name }}</span>
        <b :class="`is-${item.level}`">{{ item.level }}</b>
        <em>{{ formatPercent(item.score) }}</em>
      </li>
    </ul>
  </figure>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  overall: number
  level: string
  levels: Array<{ id: string; share: number }>
  factors: Array<{ id: string; name: string; score: number; level: string }>
  label: string
}>()

const circumference = 2 * Math.PI * 68

const toneColor = computed(() => {
  if (props.level === 'C' || props.overall >= 75) return '#ff6b6b'
  if (props.level === 'H' || props.overall >= 50) return '#ff9a4a'
  if (props.level === 'M' || props.overall >= 25) return '#f0c14a'
  return '#3ee0a0'
})

const dashOffset = computed(() => {
  const ratio = Math.max(0, Math.min(100, Number(props.overall) || 0)) / 100
  return circumference * (1 - ratio)
})

function formatPercent(value: number): string {
  return `${Number.isFinite(value) ? value.toFixed(1) : '0.0'}%`
}
</script>

<style scoped>
.risk-scan {
  display: grid;
  grid-template-columns: minmax(120px, 0.8fr) minmax(120px, 0.7fr);
  gap: 8px 12px;
  align-items: center;
  margin: 0;
  padding: 2px 0 0;
}

.risk-scan-gauge {
  position: relative;
  width: min(132px, 100%);
  margin: 0 auto;
}

.risk-scan-gauge svg {
  display: block;
  width: 100%;
  height: auto;
  transform: rotate(-90deg);
}

.risk-scan-track,
.risk-scan-arc {
  fill: none;
  stroke-width: 12;
}

.risk-scan-track {
  stroke: rgba(255, 154, 74, 0.16);
}

.risk-scan-arc {
  stroke-linecap: round;
  filter: drop-shadow(0 0 8px rgba(255, 154, 74, 0.45));
  transition: stroke-dashoffset 0.4s ease;
}

.risk-scan-center {
  position: absolute;
  inset: 0;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 2px;
}

.risk-scan-icon {
  width: 0;
  height: 0;
  border-left: 9px solid transparent;
  border-right: 9px solid transparent;
  border-bottom: 15px solid #ff9a4a;
  position: relative;
}

.risk-scan-icon::after {
  content: '!';
  position: absolute;
  left: -3px;
  top: 3px;
  color: #1a120c;
  font-size: 10px;
  font-weight: 800;
  line-height: 1;
}

.risk-scan-center strong {
  color: #d7f4ff;
  font-size: 10px;
  letter-spacing: 0.16em;
}

.risk-scan-center em {
  font-size: 22px;
  font-style: normal;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}

.risk-scan-levels,
.risk-scan-factors {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.risk-scan-levels li,
.risk-scan-factors li {
  display: grid;
  align-items: center;
  gap: 10px;
}

.risk-scan-levels li {
  grid-template-columns: 18px 24px 1fr;
}

.risk-scan-factors {
  grid-column: 1 / -1;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.risk-scan-factors li {
  grid-template-columns: minmax(0, 1fr) 16px 38px;
  padding: 5px 7px;
  border-radius: 8px;
  background: rgba(8, 28, 42, 0.35);
  box-shadow: inset 0 0 0 1px rgba(186, 236, 250, 0.12);
}

.risk-scan-tri {
  width: 0;
  height: 0;
  border-left: 7px solid transparent;
  border-right: 7px solid transparent;
  border-bottom: 12px solid #8fb6c7;
}

.risk-scan-tri.is-L { border-bottom-color: #3ee0a0; }
.risk-scan-tri.is-M { border-bottom-color: #f0c14a; }
.risk-scan-tri.is-H { border-bottom-color: #ff9a4a; }
.risk-scan-tri.is-C { border-bottom-color: #ff6b6b; }

.risk-scan-levels span,
.risk-scan-factors span {
  color: #d7f4ff;
  font-size: 11px;
  font-weight: 700;
}

.risk-scan-levels em,
.risk-scan-factors em,
.risk-scan-factors b {
  color: #e7f7ff;
  font-size: 11px;
  font-style: normal;
  font-variant-numeric: tabular-nums;
  text-align: right;
}

.risk-scan-factors b.is-L { color: #3ee0a0; }
.risk-scan-factors b.is-M { color: #f0c14a; }
.risk-scan-factors b.is-H { color: #ff9a4a; }
.risk-scan-factors b.is-C { color: #ff6b6b; }

@media (max-width: 720px) {
  .risk-scan,
  .risk-scan-factors {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {
  .risk-scan-arc {
    transition: none;
  }
}
</style>
