<template>
  <AgingWorkspaceShell
    :active="active === 'upload' ? 'upload' : 'overview'"
    :source="source"
  >
    <section class="pmi-workspace">
      <h2>{{ c.devices }}</h2>
      <nav class="pmi-tabs" :aria-label="c.devices">
        <RouterLink
          :to="{ name: 'Ot3PmiOverview', query: tabQuery }"
          :class="{ active: active === 'overview' }"
          :aria-current="active === 'overview' ? 'page' : undefined"
          ><LayoutDashboard :size="16" />{{ c.overview }}</RouterLink
        >
        <RouterLink
          :to="{ name: 'Ot3PmiMonitor', query: tabQuery }"
          :class="{ active: active === 'monitor' }"
          :aria-current="active === 'monitor' ? 'page' : undefined"
          ><Monitor :size="16" />{{ c.monitor }}</RouterLink
        >
      </nav>
      <slot />
      <Ot3PmiAutomationPanel :source="source" />
      <AgingOperationsPanel kind="ot3_pmi" />
    </section>
  </AgingWorkspaceShell>
</template>
<script setup lang="ts">
import { computed } from "vue";
import { RouterLink, useRoute } from "vue-router";
import { LayoutDashboard, Monitor } from "@lucide/vue";
import { useAppLocale } from "@/i18n";
import { ot3PmiEn, ot3PmiZh } from "@/i18n/locales/ot3Pmi";
import Ot3PmiAutomationPanel from "@/components/Ot3PmiAutomationPanel.vue";
import AgingOperationsPanel from "@/components/AgingOperationsPanel.vue";
import AgingWorkspaceShell from "./AgingWorkspaceShell.vue";
const props = defineProps<{
  active: "overview" | "monitor" | "upload";
  source?: string;
}>();
const route = useRoute();
const tabQuery = computed(() => ({
  ...route.query,
  source: props.source || route.query.source,
}));
const { locale } = useAppLocale();
const c = computed(() => (locale.value === "zh-CN" ? ot3PmiZh : ot3PmiEn));
</script>
<style scoped>
.pmi-workspace {
  min-width: 0;
  padding-top: 24px;
  color: #284a39;
}
h2 {
  margin: 0 0 16px;
  font-size: 20px;
  color: inherit;
}
.pmi-tabs {
  display: flex;
  gap: 8px;
  padding: 4px;
  border-radius: 9px;
  background: #eaf0ed;
  width: fit-content;
  max-width: 100%;
  box-sizing: border-box;
  margin-bottom: 20px;
}
.pmi-tabs a {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 10px 16px;
  border-radius: 6px;
  color: #61786d;
  font-size: 14px;
  text-decoration: none;
}
.pmi-tabs a.active {
  background: #fff;
  color: #177b68;
  font-weight: 600;
  box-shadow: 0 1px 4px #284a3914;
}
.pmi-tabs a:focus-visible {
  outline: 2px solid #177b68;
}
@media (max-width: 520px) {
  .pmi-tabs {
    width: 100%;
  }
  .pmi-tabs a {
    flex: 1;
    padding: 10px 8px;
    font-size: 13px;
  }
}
</style>
