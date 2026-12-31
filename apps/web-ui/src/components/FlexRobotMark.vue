<template>
  <span class="flex-robot-mark" role="img" :aria-label="label">
    <img class="flex-body" :src="flexBody" alt="" />
    <span class="flex-screen" aria-hidden="true">
      <svg viewBox="0 0 176 134" preserveAspectRatio="xMidYMid slice">
        <rect width="176" height="134" fill="#ffffff" />
        <text x="8" y="16" class="flex-screen-title">Running</text>
        <text x="8" y="28" class="flex-screen-sub">Reverse MiSeq Library Preparation</text>
        <text x="168" y="16" text-anchor="end" class="flex-screen-title">Step 818/888</text>
        <circle cx="66" cy="64" r="16" fill="#e12626" />
        <path d="M59.5 57.5 L72.5 70.5 M72.5 57.5 L59.5 70.5" stroke="#fff" stroke-width="3.2" stroke-linecap="round" />
        <circle cx="110" cy="64" r="16" fill="#1d6fe8" />
        <rect x="104.2" y="56.5" width="4.2" height="15" rx="1" fill="#fff" />
        <rect x="111.6" y="56.5" width="4.2" height="15" rx="1" fill="#fff" />
        <rect x="8" y="96" width="160" height="16" rx="3" fill="#c5ddf6" />
        <text x="88" y="107" text-anchor="middle" class="flex-screen-status">Dispensing 5.00 µL into well A1 of Indices in Slot C3 at 22.00 µL/sec</text>
        <circle cx="80" cy="124" r="2.4" fill="#6b6b6b" />
        <circle cx="88" cy="124" r="2.4" fill="#c8c8c8" />
        <circle cx="96" cy="124" r="2.4" fill="#c8c8c8" />
      </svg>
    </span>
    <img class="flex-head" :src="flexHead" alt="" />
  </span>
</template>

<script setup lang="ts">
import flexBody from '@/assets/dashboard/flex-body.png'
import flexHead from '@/assets/dashboard/flex-head.png'

withDefaults(defineProps<{ label?: string }>(), {
  label: 'Opentrons Flex',
})
</script>

<style scoped>
.flex-robot-mark {
  position: relative;
  display: block;
  width: 132px;
  aspect-ratio: 642 / 584;
  align-self: center;
  overflow: hidden;
  filter: drop-shadow(0 0 12px rgba(56, 196, 232, 0.22));
}

.flex-body,
.flex-head {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
  pointer-events: none;
  user-select: none;
}

.flex-screen {
  position: absolute;
  z-index: 1;
  top: 36.986%;
  left: 52.336%;
  width: 13.707%;
  height: 11.473%;
  overflow: hidden;
  border-radius: 1px;
  background: #fff;
  box-shadow:
    0 0 5px rgba(210, 236, 255, 0.95),
    inset 0 0 0 0.5px rgba(255, 255, 255, 0.7);
  pointer-events: none;
}

.flex-screen svg {
  display: block;
  width: 100%;
  height: 100%;
}

.flex-screen-title {
  fill: #1a1a1a;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 9px;
  font-weight: 700;
}

.flex-screen-sub,
.flex-screen-status {
  fill: #3a3a3a;
  font-family: Arial, Helvetica, sans-serif;
  font-size: 6.2px;
}

.flex-screen-status {
  fill: #35506a;
  font-size: 5.4px;
}

.flex-head {
  z-index: 2;
  animation: flex-pipette 6.4s ease-in-out infinite;
}

@keyframes flex-pipette {
  0%,
  10% { transform: translate(0, 0); }
  24% { transform: translate(-11.5%, 0); }
  34% { transform: translate(-11.5%, 7.2%); }
  44% { transform: translate(-11.5%, 0); }
  58% { transform: translate(-4%, 0); }
  68% { transform: translate(-4%, 6.4%); }
  78% { transform: translate(-4%, 0); }
  90%,
  100% { transform: translate(0, 0); }
}

@media (max-width: 980px) {
  .flex-robot-mark {
    width: 108px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .flex-head {
    animation: none;
  }
}
</style>
