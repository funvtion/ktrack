import { AxiosError, type AxiosAdapter, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { handleMock } from './handlers'

/**
 * 把 axios 的请求交给内存路由表处理。
 *
 * 这里刻意保留 180–380ms 的随机延迟：页面必须能真实展示加载态，
 * 否则"三态"只在代码里存在、演示时看不到。
 */
export const mockAdapter: AxiosAdapter = async (config) => {
  const method = (config.method ?? 'get').toUpperCase()
  const url = config.url ?? ''
  const headers = (config.headers ?? {}) as Record<string, string | undefined>
  const authorization = headers.Authorization ?? headers.authorization
  const query = (config.params ?? {}) as Record<string, string>

  // 真实上传用 multipart（FormData），Mock 里先摊平成 JSON 再交给内存路由（C-02）
  let body: unknown = config.data
  if (typeof FormData !== 'undefined' && body instanceof FormData) {
    const courseId = String(body.get('course_id') ?? '')
    const file = body.get('file')
    const csv = file instanceof Blob ? await file.text() : ''
    body = { course_id: courseId, csv }
  }

  const result = handleMock(method, url, body, query, authorization)

  await new Promise((resolve) => {
    setTimeout(resolve, 180 + Math.round(Math.random() * 200))
  })

  const response: AxiosResponse = {
    data: result.data,
    status: result.status,
    statusText: result.status < 400 ? 'OK' : 'Error',
    headers: {},
    config: config as InternalAxiosRequestConfig,
  }

  if (result.status >= 400) {
    const detail = (result.data as { detail?: string } | null)?.detail ?? 'Mock 请求失败'
    throw new AxiosError(detail, 'ERR_BAD_RESPONSE', config as InternalAxiosRequestConfig, null, response)
  }

  return response
}
