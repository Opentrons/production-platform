import { defineStore } from 'pinia'
import { authApi, type AuthUser } from '@/scripts/api/auth'
import { csrfToken } from '@/scripts/api/http'
import {
  DEFAULT_ROLE_PERMISSIONS,
  normalizePermissions,
  type RolePermissions,
} from '@/scripts/access/permissions'

interface AuthState {
  user: AuthUser | null
  permissions: RolePermissions
  permissionsLoaded: boolean
  initialized: boolean
  checking: boolean
}

export const useAuthStore = defineStore('auth', {
  state: (): AuthState => ({
    user: null,
    permissions: { ...DEFAULT_ROLE_PERMISSIONS },
    permissionsLoaded: false,
    initialized: false,
    checking: false,
  }),
  getters: {
    authenticated: state => Boolean(state.user),
  },
  actions: {
    async loadPermissions(): Promise<void> {
      try {
        const { data } = await authApi.permissions()
        this.permissions = normalizePermissions(data.permissions)
        this.permissionsLoaded = true
      } catch {
        this.permissions = { ...DEFAULT_ROLE_PERMISSIONS }
        this.permissionsLoaded = false
      }
    },
    async restore(): Promise<boolean> {
      if (this.initialized) return Boolean(this.user)
      if (this.checking) {
        while (this.checking) await new Promise(resolve => window.setTimeout(resolve, 20))
        return Boolean(this.user)
      }
      this.checking = true
      try {
        // The CSRF cookie is intentionally readable and is issued with every
        // authenticated session. Without it there is no session to restore,
        // so avoid blocking navigation on an unnecessary backend request.
        if (!csrfToken()) {
          this.user = null
          return false
        }
        try {
          const { data } = await authApi.me()
          this.user = data.user
        } catch {
          await authApi.refresh()
          const { data } = await authApi.me()
          this.user = data.user
        }
        await this.loadPermissions()
      } catch {
        this.user = null
        this.permissions = { ...DEFAULT_ROLE_PERMISSIONS }
        this.permissionsLoaded = false
      } finally {
        this.checking = false
        this.initialized = true
      }
      return Boolean(this.user)
    },
    async login(username: string, password: string): Promise<void> {
      const { data } = await authApi.login(username, password)
      this.user = data.user
      this.initialized = true
      await this.loadPermissions()
    },
    async logout(): Promise<void> {
      try {
        await authApi.logout()
      } finally {
        this.user = null
        this.permissions = { ...DEFAULT_ROLE_PERMISSIONS }
        this.permissionsLoaded = false
        this.initialized = true
      }
    },
  },
})
