import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { authApi, bindAuth, type LoginPayload, type RegisterPayload, type Role, type SessionUser } from '@/api'

const ACCESS_KEY = 'ktrack.access_token'
const REFRESH_KEY = 'ktrack.refresh_token'

let expiredHandler: (() => void) | null = null

/** 由 router 在实例化后注册：401 时跳登录页并带上当前地址 */
export function setSessionExpiredHandler(handler: () => void): void {
  expiredHandler = handler
}

export const useSessionStore = defineStore('session', () => {
  const accessToken = ref<string | null>(localStorage.getItem(ACCESS_KEY))
  const refreshToken = ref<string | null>(localStorage.getItem(REFRESH_KEY))
  const user = ref<SessionUser | null>(null)
  const loading = ref(false)

  const isAuthenticated = computed(() => Boolean(accessToken.value))
  const roles = computed<Role[]>(() => user.value?.roles ?? [])
  const displayName = computed(() => user.value?.display_name ?? '未登录')
  const primaryRole = computed<Role>(() => {
    if (roles.value.includes('admin')) return 'admin'
    if (roles.value.includes('teacher')) return 'teacher'
    return 'student'
  })
  const homePath = computed(() => {
    if (primaryRole.value === 'admin') return '/admin/stats'
    if (primaryRole.value === 'teacher') return '/teach/classes'
    return '/my-analytics'
  })

  function persist(access: string | null, refresh: string | null): void {
    accessToken.value = access
    refreshToken.value = refresh
    if (access) localStorage.setItem(ACCESS_KEY, access)
    else localStorage.removeItem(ACCESS_KEY)
    if (refresh) localStorage.setItem(REFRESH_KEY, refresh)
    else localStorage.removeItem(REFRESH_KEY)
  }

  function clear(): void {
    persist(null, null)
    user.value = null
  }

  async function login(payload: LoginPayload): Promise<void> {
    loading.value = true
    try {
      const tokens = await authApi.login(payload)
      persist(tokens.access_token, tokens.refresh_token)
      // 登录响应不含用户资料（C-01），必须再查 /users/me
      await fetchMe()
    } finally {
      loading.value = false
    }
  }

  async function register(payload: RegisterPayload): Promise<'logged-in' | 'registered'> {
    loading.value = true
    try {
      // 注册只返回 UserOut，不签发令牌（C-01）：成功后再显式登录一次
      await authApi.register(payload)
      try {
        const tokens = await authApi.login({
          username: payload.username,
          password: payload.password,
        })
        persist(tokens.access_token, tokens.refresh_token)
        await fetchMe()
        return 'logged-in'
      } catch {
        // 账号已创建但自动登录失败：交回页面提示去登录，不能报成注册失败
        clear()
        return 'registered'
      }
    } finally {
      loading.value = false
    }
  }

  async function fetchMe(): Promise<SessionUser> {
    const profile = await authApi.me()
    user.value = profile
    return profile
  }

  async function logout(): Promise<void> {
    try {
      await authApi.logout()
    } catch {
      // 登出失败不应阻塞本地清理：令牌已在服务端可能已黑名单，本地必须清干净
    } finally {
      clear()
    }
  }

  function hasRole(...wanted: Role[]): boolean {
    return wanted.some((role) => roles.value.includes(role))
  }

  // 令牌注入、401 处理统一交给 http 层，store 只负责状态
  bindAuth({
    getAccessToken: () => accessToken.value,
    getRefreshToken: () => refreshToken.value,
    setTokens: (access, refresh) => persist(access, refresh ?? refreshToken.value),
    onUnauthorized: () => {
      clear()
      expiredHandler?.()
    },
  })

  return {
    accessToken,
    refreshToken,
    user,
    loading,
    isAuthenticated,
    roles,
    displayName,
    primaryRole,
    homePath,
    login,
    register,
    fetchMe,
    logout,
    clear,
    hasRole,
  }
})
