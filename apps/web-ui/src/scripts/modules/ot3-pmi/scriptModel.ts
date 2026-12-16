import type { PmiMode } from "@/scripts/api/ot3Pmi";
export const pmiStages = [
  "1/4 Lifetime",
  "1/2 Lifetime",
  "3/4 Lifetime",
  "1 Lifetime",
];
// Show the child command. The backend tracks its exit and validates the resulting CSV.
export function pmiScript(
  mode: PmiMode,
  cycles: number,
  phase: string,
  automatic = true,
) {
  if (
    !["low_throughput", "high_throughput_1000"].includes(mode) ||
    !Number.isInteger(cycles) ||
    cycles < 1 ||
    cycles > 1000000 ||
    !pmiStages.includes(phase)
  )
    throw new Error("invalid_parameters");
  const suffix =
    mode === "low_throughput" ? "low_throughput" : "high_throughput";
  const progress =
    phase === "1 Lifetime"
      ? "1_1"
      : phase.replace(" Lifetime", "").replace("/", "_");
  return `nohup python3 -u -m hardware_testing.scripts.gantry_z_${suffix} --cycles ${cycles} --progress ${progress} > /data/logs/gantry_z_${suffix}.log 2>&1 < /dev/null &`;
}

export const pmiDurationDays: Record<PmiMode, number> = {
  low_throughput: 6.9,
  high_throughput_1000: 5.63,
};
export function pmiNextStage(stage: string) {
  const index = pmiStages.indexOf(stage);
  return index >= 0 ? pmiStages[index + 1] : undefined;
}
// The date picker emits a wall-clock time in Beijing, independent of the browser timezone.
export function pmiScheduleEnd(completedAt: string, mode: PmiMode) {
  if (!completedAt) return "";
  const start = Date.parse(`${completedAt}+08:00`);
  if (!Number.isFinite(start)) return "";
  return new Date(start + pmiDurationDays[mode] * 86400000 + 8 * 3600000)
    .toISOString().slice(0, 19).replace("T", " ");
}
