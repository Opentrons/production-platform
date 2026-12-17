import type { AuthRole } from '@/scripts/api/auth'

export const ACCESS_MODULES = [
  'product_line_tests',
  'dashboard',
  'versions',
  'engineering_changes',
  'online_tools',
  'downloads',
  'agent',
  'defect_analysis',
  'system_settings',
  'account_management',
  'access_permissions',
] as const

export type AccessModule = (typeof ACCESS_MODULES)[number]

export const CONFIGURABLE_ROLES = ['admin', 'engineer', 'operator', 'guest'] as const

export type ConfigurableRole = (typeof CONFIGURABLE_ROLES)[number]

export type RolePermissions = Record<string, AccessModule[]>

export const DEFAULT_ROLE_PERMISSIONS: RolePermissions = {
  admin: [...ACCESS_MODULES],
  engineer: ACCESS_MODULES.filter(
    module => module !== 'account_management' && module !== 'access_permissions',
  ),
  operator: ['product_line_tests'],
  guest: [],
}

const MODULE_PATH_MATCHERS: Record<AccessModule, (path: string) => boolean> = {
  product_line_tests: path =>
    ['/home', '/devices', '/test-cases', '/data', '/messages'].some(
      prefix => path === prefix || path.startsWith(`${prefix}/`),
    ) || path.startsWith('/message/'),
  dashboard: path => path === '/',
  versions: path => path === '/versions' || path === '/test-versions' || path.startsWith('/versions/') || path.startsWith('/test-versions/'),
  engineering_changes: path => path.startsWith('/information/'),
  online_tools: path => path.startsWith('/tools/'),
  downloads: path => path === '/downloads' || path.startsWith('/downloads/'),
  agent: path => path === '/agent' || path.startsWith('/agent/'),
  defect_analysis: path => path.startsWith('/production/defect-search'),
  system_settings: path => path === '/settings' || path.startsWith('/settings/'),
  account_management: () => false,
  access_permissions: () => false,
}

export function normalizePermissions(input?: RolePermissions | null): RolePermissions {
  const result: RolePermissions = {
    admin: [...DEFAULT_ROLE_PERMISSIONS.admin],
    engineer: [...DEFAULT_ROLE_PERMISSIONS.engineer],
    operator: [...DEFAULT_ROLE_PERMISSIONS.operator],
    guest: [...DEFAULT_ROLE_PERMISSIONS.guest],
  }
  if (!input) return result
  for (const role of CONFIGURABLE_ROLES) {
    const modules = input[role]
    if (!Array.isArray(modules)) continue
    const allowed = new Set<AccessModule>()
    for (const module of modules) {
      if ((ACCESS_MODULES as readonly string[]).includes(module)) {
        allowed.add(module as AccessModule)
      }
    }
    if (role === 'admin') {
      allowed.add('account_management')
      allowed.add('access_permissions')
    }
    result[role] = ACCESS_MODULES.filter(module => allowed.has(module))
  }
  return result
}

export function modulesForRole(permissions: RolePermissions, role: string | null | undefined): AccessModule[] {
  if (!role) return []
  if (role === 'admin') {
    const modules = new Set(permissions.admin || DEFAULT_ROLE_PERMISSIONS.admin)
    modules.add('account_management')
    modules.add('access_permissions')
    return ACCESS_MODULES.filter(module => modules.has(module))
  }
  if (Array.isArray(permissions[role])) return permissions[role]
  if (Array.isArray(DEFAULT_ROLE_PERMISSIONS[role])) return DEFAULT_ROLE_PERMISSIONS[role]
  // Legacy roles such as viewer / device_operator keep engineer-like access.
  return [...DEFAULT_ROLE_PERMISSIONS.engineer]
}

export function hasModule(
  permissions: RolePermissions,
  role: string | null | undefined,
  module: AccessModule,
): boolean {
  return modulesForRole(permissions, role).includes(module)
}

export function moduleForPath(path: string): AccessModule | null {
  for (const module of ACCESS_MODULES) {
    if (MODULE_PATH_MATCHERS[module](path)) return module
  }
  return null
}

export function canAccessPath(
  permissions: RolePermissions,
  role: string | null | undefined,
  path: string,
): boolean {
  const module = moduleForPath(path)
  if (!module) return Boolean(role)
  return hasModule(permissions, role, module)
}

export function defaultPathForRole(
  permissions: RolePermissions,
  role: string | null | undefined,
): string {
  const modules = modulesForRole(permissions, role)
  if (modules.includes('dashboard')) return '/'
  if (modules.includes('product_line_tests')) return '/home'
  if (modules.includes('downloads')) return '/downloads'
  if (modules.includes('versions')) return '/versions'
  if (modules.includes('agent')) return '/agent'
  if (modules.includes('defect_analysis')) return '/production/defect-search/test-failures'
  if (modules.includes('engineering_changes')) return '/information/ecn'
  if (modules.includes('online_tools')) return '/tools/bridge-gpt-token'
  if (modules.includes('system_settings')) return '/settings'
  return '/login'
}

export function isConfigurableRole(role: AuthRole | string): role is ConfigurableRole {
  return (CONFIGURABLE_ROLES as readonly string[]).includes(role)
}
