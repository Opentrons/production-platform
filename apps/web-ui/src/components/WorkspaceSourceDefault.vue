<template>
  <span class="team-source"
    ><el-button :loading="saving" :disabled="!source" @click="save">{{
      c.serverDefault
    }}</el-button
    ><small role="status">{{ message }}</small></span
  >
</template>
<script setup lang="ts">
import { computed, ref } from "vue";
import { useAppLocale } from "@/i18n";
import { workspaceApi, type TestKind } from "@/scripts/api/agingWorkspace";
import {
  agingOperationsZh,
  agingOperationsEn,
} from "@/i18n/locales/agingOperations";
const props = defineProps<{ kind: TestKind; source: string }>();
const { locale } = useAppLocale();
const c = computed(() =>
  locale.value === "zh-CN" ? agingOperationsZh : agingOperationsEn,
);
const saving = ref(false),
  message = ref("");
async function save() {
  saving.value = true;
  message.value = "";
  try {
    await workspaceApi.saveConfig(props.kind, props.source);
    message.value = c.value.saved;
  } catch {
    message.value = c.value.failed;
  } finally {
    saving.value = false;
  }
}
</script>
<style scoped>
.team-source {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
small {
  color: #61786d;
}
</style>
