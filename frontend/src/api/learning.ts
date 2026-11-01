import { get, post, put } from './http'
import type {
  CauseCode,
  ErrorStats,
  GradeSummary,
  LearningCurve,
  MasteryTable,
  Page,
  RecommendItem,
  WrongQuestion,
} from './types'

export interface WrongQuery {
  page?: number
  size?: number
  knowledge_id?: string
  cause?: string
  status?: string
}

export interface RetryResult {
  is_correct: boolean
  correct_answer: Record<string, unknown>
  mastery_change: {
    knowledge_id: string
    knowledge_name: string
    before: number
    after: number
    level: string
  }
}

export const learningApi = {
  wrongQuestions: (query: WrongQuery = {}) => get<Page<WrongQuestion>>('/wrong-questions', { ...query }),
  setCause: (id: string, cause: CauseCode) => put<WrongQuestion>(`/wrong-questions/${id}/cause`, { cause }),
  retry: (id: string, answer: string[]) =>
    post<RetryResult>(`/wrong-questions/${id}/retry`, { answer }),
  errorStats: (studentId: string) => get<ErrorStats>(`/students/${studentId}/error-stats`),
  recommendNext: (studentId: string) =>
    get<RecommendItem>(`/students/${studentId}/recommend-next`),
  recommend: (limit = 5) => get<RecommendItem[]>('/recommend', { limit }),

  masteryTable: (classId: string) => get<MasteryTable>(`/classes/${classId}/mastery-table`),
  learningCurve: (studentId: string, days = 30) =>
    get<LearningCurve>(`/students/${studentId}/learning-curve`, { days }),
  gradeSummary: (classId: string) => get<GradeSummary>(`/classes/${classId}/grade-summary`),
}
