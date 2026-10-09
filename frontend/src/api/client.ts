import axios from 'axios'

export interface ReplayResult {
  n_students: number
  n_steps: number
  mastery_trajectory: number[][]
  final_mastery: number[]
  next_p_correct: number[]
}

const http = axios.create({
  baseURL: '/api/v1',
  timeout: 10000,
})

// 后端把校验错误放在 detail 里（FastAPI 约定），这里统一转成可读消息
http.interceptors.response.use(
  (response) => response,
  (error) => {
    const detail = error.response?.data?.detail
    const text =
      typeof detail === 'string' ? detail : `请求失败：${error.code ?? error.message ?? 'NETWORK'}`
    return Promise.reject(new Error(text))
  },
)

export async function replay(observations: number[][]): Promise<ReplayResult> {
  const { data } = await http.post<ReplayResult>('/analytics/replay', { observations })
  return data
}

export default http
