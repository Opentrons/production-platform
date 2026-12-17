import { workspaceApi } from "@/scripts/api/agingWorkspace";
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { useAppLocale } from "@/i18n";
import { ot3PmiEn, ot3PmiZh } from "@/i18n/locales/ot3Pmi";
import {
  pmiApi,
  OT3_PMI_SOURCE,
  type PmiDashboard,
} from "@/scripts/api/ot3Pmi";
import { useAuthStore } from "@/scripts/stores/auth";
import { spreadsheetId } from "@/scripts/modules/aging-validation/dashboardSnapshot";

export function usePmiSource(loadReport = true) {
  const route = useRoute();
  const auth = useAuthStore();
  const { locale } = useAppLocale();
  const c = computed(() => (locale.value === "zh-CN" ? ot3PmiZh : ot3PmiEn));
  const account = auth.user?.id || "";
  const prefix = `ot3-pmi:v1:${encodeURIComponent(account)}:`;
  const source = ref(OT3_PMI_SOURCE);
  const data = ref<PmiDashboard | null>(null);
  const loading = ref(false);
  const error = ref("");
  const auto = ref(false);
  let disposed = false;
  let retry: ReturnType<typeof setTimeout> | undefined;
  let timer: ReturnType<typeof setInterval> | undefined;
  let checks = 0;

  async function load(refresh = false, pending = false) {
    if (!loadReport || disposed || loading.value) return;
    if (!pending) checks = 0;
    if (retry) clearTimeout(retry);
    const id = spreadsheetId(source.value);
    if (!id) {
      error.value = c.value.failed;
      return;
    }
    if (data.value?.spreadsheet_id !== id) {
      data.value = null;
      try {
        const saved = JSON.parse(
          localStorage.getItem(`${prefix}snapshot:${id}`) || "null",
        );
        if (
          saved?.spreadsheet_id === id &&
          Array.isArray(saved.devices) &&
          saved.summary
        ) {
          data.value = {
            ...saved,
            cached: true,
            stale: Date.now() - Date.parse(saved.fetched_at) > 600000,
          };
        }
      } catch {
        /* Optional browser cache. */
      }
    }
    loading.value = true;
    error.value = "";
    try {
      const response = await pmiApi.dashboard(source.value, refresh);
      if (disposed) return;
      data.value = response.data;
      error.value = response.data.cache_error || "";
      try {
        localStorage.setItem(`${prefix}source`, source.value);
        localStorage.setItem(
          `${prefix}snapshot:${id}`,
          JSON.stringify(data.value),
        );
      } catch {
        /* Optional browser cache. */
      }
      if (data.value.cache?.refreshing && checks++ < 40)
        retry = setTimeout(() => {
          void load(false, true);
        }, 3000);
    } catch (exception: any) {
      if (!disposed) {
        error.value = exception?.response?.data?.detail || c.value.failed;
        if (data.value) data.value.stale = true;
      }
    } finally {
      loading.value = false;
    }
  }
  onMounted(async () => {
    try {
      source.value =
        typeof route.query.source === "string"
          ? route.query.source
          : localStorage.getItem(`${prefix}source`) || OT3_PMI_SOURCE;
      auto.value = localStorage.getItem(`${prefix}auto`) === "true";
    } catch {
      /* Defaults work without storage. */
    }
    let personal = false;
    try {
      personal = !!localStorage.getItem(`${prefix}source`);
    } catch {
      /* Optional storage. */
    }
    if (typeof route.query.source !== "string" && !personal) {
      try {
        source.value = (await workspaceApi.config("ot3_pmi")).data.source;
      } catch {
        /* Built-in source remains available. */
      }
    }
    if (disposed) return;
    document.addEventListener("visibilitychange", focusRefresh);
    window.addEventListener("ot3-pmi-uploaded", uploaded);
    void load();
    timer = setInterval(() => {
      if (auto.value && !document.hidden) void load();
    }, 600000);
  });
  watch(auto, (value) => {
    try {
      localStorage.setItem(`${prefix}auto`, String(value));
    } catch {
      /* Optional storage. */
    }
  });
  function uploaded(event:Event){if(spreadsheetId((event as CustomEvent).detail?.source||'')===spreadsheetId(source.value))void load(true)}
  function focusRefresh() {
    if (
      !document.hidden &&
      (!data.value || Date.now() - Date.parse(data.value.fetched_at) > 600000)
    )
      void load();
  }
  onUnmounted(() => {
    document.removeEventListener("visibilitychange", focusRefresh);
    window.removeEventListener("ot3-pmi-uploaded", uploaded);
    disposed = true;
    if (timer) clearInterval(timer);
    if (retry) clearTimeout(retry);
  });
  return { source, data, loading, error, auto, load, c, locale };
}
