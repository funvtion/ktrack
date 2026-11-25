import axios, {
  AxiosError,
  type AxiosInstance,
  type AxiosRequestConfig,
  type InternalAxiosRequestConfig,
} from 'axios'
import type { TokenPair } from './types'
import { mockAdapter } from './mock/adapter'

/**
 * 统一 HTTP 客户端。
 *
 * 约定：
 * - 所有请求走 /api/v1（dev 由 vite proxy 转发，生产由 nginx 反代）；
 * - access token 由会话层通过 bindAuth 注入，避免 http ↔ store 循环依赖；
 * - 401 先尝试用 refresh token 静默续期一次，失败才登出；
 * - 403 不登出，交给页面渲染无权限提示。
 */

const BASE_URL = import.meta.env.VITE_API_BASE ?? '/api/v1'

const MOCK_FLAG = (import.meta.env.VITE_USE_MOCK ?? String(import.meta.env.DEV)) !== 'false'
// 默认值按环境区分：dev 默认开 Mock（后端业务接口尚未就绪），生产构建默认关（走真实 /api）。
// 这样即使 .env.production 被 .gitignore 忽略，镜像构建出来也不会误用演示数据。
const MOCK_QUERY =
  typeof window === 'undefined'
    ? null
    : new URLSearchParams(window.location.search).get('mock')

export const isMockMode = MOCK_QUERY === '0' ? false : MOCK_QUERY === '1' || MOCK_FLAG

export class ApiError extends Error {
  readonly status: number

  readonly detail: unknown

  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

interface AuthBindings {
  getAccessToken: () => string | null
  getRefreshToken: () => string | null
  setTokens: (access: string, refresh?: string) => void
  onUnauthorized: () => void
}

let bindings: AuthBindings | null = null

export function bindAuth(next: AuthBindings): void {
  bindings = next
}

export function extractMessage(payload: unknown): string {
  if (!payload) return ''
  if (typeof payload === 'string') return payload
  if (typeof payload === 'object') {
    const detail = (payload as { detail?: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (item && typeof item === 'object' && 'msg' in item) {
            const record = item as { msg?: unknown; loc?: unknown }
            const loc = Array.isArray(record.loc) ? record.loc.join('.') : ''
            return loc ? `${loc}: ${String(record.msg)}` : String(record.msg)
          }
          return String(item)
        })
        .join('；')
    }
    const message = (payload as { message?: unknown }).message
    if (typeof message === 'string') return message
  }
  return ''
}

export const http: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 15000,
})

// Mock 开关：默认开启（见 .env.development），构建产物里由 .env.production 关闭。
// 一律走内存路由，不发真实网络请求。
if (isMockMode) {
  http.defaults.adapter = mockAdapter
}

let refreshing: Promise<string | null> | null = null

async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = bindings?.getRefreshToken()
  if (!refreshToken) return null
  try {
    const { data } = await axios.post<TokenPair>(`${BASE_URL}/auth/refresh`, {
      refresh_token: refreshToken,
    })
    bindings?.setTokens(data.access_token, data.refresh_token)
    return data.access_token
  } catch {
    return null
  }
}

http.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const token = bindings?.getAccessToken()
  if (token) {
    config.headers.set('Authorization', `Bearer ${token}`)
  }
  return config
})

http.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const config = error.config as (InternalAxiosRequestConfig & { _retried?: boolean }) | undefined
    const status = error.response?.status ?? 0
    const url = config?.url ?? ''
    const isAuthEntry = url.includes('/auth/login') || url.includes('/auth/refresh')

    if (status === 401 && config && !config._retried && !isAuthEntry) {
      config._retried = true
      refreshing = refreshing ?? refreshAccessToken().finally(() => { refreshing = null })
      const token = await refreshing
      if (token) {
        config.headers.set('Authorization', `Bearer ${token}`)
        return http.request(config)
      }
      bindings?.onUnauthorized()
    } else if (status === 401 && !isAuthEntry) {
      bindings?.onUnauthorized()
    }

    const message =
      extractMessage(error.response?.data) ||
      (status ? `请求失败（HTTP ${status}）` : '网络异常，请检查后端是否已启动')
    return Promise.reject(new ApiError(status, message, error.response?.data))
  },
)

export async function get<T>(url: string, params?: Record<string, unknown>, signal?: AbortSignal): Promise<T> {
  const { data } = await http.get<T>(url, { params, signal })
  return data
}

export async function post<T>(url: string, body?: unknown, config?: AxiosRequestConfig): Promise<T> {
  const { data } = await http.post<T>(url, body, config)
  return data
}

export async function put<T>(url: string, body?: unknown): Promise<T> {
  const { data } = await http.put<T>(url, body)
  return data
}

export async function patch<T>(url: string, body?: unknown): Promise<T> {
  const { data } = await http.patch<T>(url, body)
  return data
}

export async function del<T = void>(url: string): Promise<T> {
  const { data } = await http.delete<T>(url)
  return data
}

/** 下载 CSV 等文件：返回 Blob 并触发浏览器保存 */
export async function download(url: string, filename: string): Promise<void> {
  const response = await http.get(url, { responseType: 'blob' })
  const payload = response.data as Blob | string
  // Mock 层返回的是 CSV 字符串，真实后端返回 Blob，两种都要能落盘
  const blob = payload instanceof Blob ? payload : new Blob([payload], { type: 'text/csv;charset=utf-8' })
  const blobUrl = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = blobUrl
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(blobUrl)
}

export default http
