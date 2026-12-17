import { progressOptions } from './uploadPlan.ts'

export type LifetimeMode = 'robot' | 'rig'
export interface LifetimeScriptParameters { mode?: LifetimeMode; cycles: number; force: number; slot: number; height: number; fast: boolean }
export function scriptRequestKey() { return globalThis.crypto?.randomUUID?.() || `aging-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}` }
export function shellQuote(value: string) { return "'" + value.replaceAll("'", "'\\''") + "'" }
export function lifetimeScript(parameters: LifetimeScriptParameters, phase: string, completedStage?: string, batchId = '') {
  const { mode = 'robot', cycles, force, slot, height, fast } = parameters
  if (mode !== 'robot' && mode !== 'rig') throw new Error('invalid_parameters')
  if (!progressOptions.includes(phase) || !Number.isInteger(cycles) || cycles < 1 || cycles > 10000000 || !Number.isInteger(force) || force <= 0 || force > 100 || !Number.isInteger(slot) || slot < 1 || slot > 12 || !Number.isInteger(height) || height <= 0 || height > 500) throw new Error('invalid_parameters')
  const progressLabel = phase.replace(' Lifetime', '').replace('/', '_')
  if (batchId && !/^[A-Za-z0-9-]{1,32}$/.test(batchId)) throw new Error('invalid_batch_id')
  const module = 'hardware_testing.scripts.gripper_lifetime_test'
  return `nohup python3 -u -m ${module} --mode ${mode} --cycles ${cycles} --force ${force} --slot ${slot} --height ${height}${fast ? ' --fast' : ''} --progress ${progressLabel} --expected-sn "$GRIPPER_SN"${batchId ? ` --batch-id ${shellQuote(batchId)}` : ''} > /data/logs/gripper-lifetime-console.log 2>&1 < /dev/null &`
}
