/**
 * API 客户端统一出口。
 *
 * 页面只从这里 import，不直接碰 axios —— 这样 mock 开关、令牌注入、
 * 错误提示三件事永远只有一处实现。
 */
export { authApi } from './auth'
export { classApi } from './classes'
export { courseApi } from './courses'
export { questionApi } from './questions'
export { attemptApi } from './attempts'
export { learningApi } from './learning'
export { adminApi } from './admin'
export {
  officialAttemptApi,
  publicationApi,
  questionRequestApi,
  studentPublicationApi,
  testDraftApi,
  tracingApi,
} from './m4'
export { ApiError, bindAuth, isMockMode } from './http'
export type { GeneratedQuestion, GenerateResult, ImportReport as QuestionImportReport, QuestionQuery } from './questions'
export type * from './types'
export type * from './m4Types'
