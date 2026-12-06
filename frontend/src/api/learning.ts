import { download, get, post, put } from './http'
import type {
  CauseCode,
  ErrorStats,
  GradeSummary,
  LearningCurve,
  MasteryTable,
  Page,
  ProviderName,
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

export interface LearningArchive {
  id: string
  class_id: string
  created_at: string
}

export interface WrongExplanation {
  text: string
  reference_explanation: string | null
  provider: ProviderName
}

export const learningApi = {
  wrongQuestions: (query: WrongQuery = {}) => get<Page<WrongQuestion>>('/wrong-questions', { ...query }),
  studentWrongQuestions: (studentId: string, classId: string, page: number) =>
    get<Page<WrongQuestion>>(`/students/${studentId}/wrong-questions`, { class_id: classId, page, size: 10 }),
  setCause: (id: string, cause: CauseCode) => put<WrongQuestion>(`/wrong-questions/${id}/cause`, { cause }),
  retry: (id: string, answer: string[], idempotencyKey: string) =>
    post<RetryResult>(`/wrong-questions/${id}/retry`, { answer, idempotency_key: idempotencyKey }),
  explanation: (id: string) =>
    post<WrongExplanation>(`/wrong-questions/${id}/explanation`, {}),
  errorStats: (studentId: string, courseId?: string) =>
    get<ErrorStats>(`/students/${studentId}/error-stats`, { course_id: courseId }),
  recommendNext: (studentId: string) =>
    get<RecommendItem | null>(`/students/${studentId}/recommend-next`),
  recommend: (limit = 5) => get<RecommendItem[]>('/recommend', { limit }),

  masteryTable: (classId: string) => get<MasteryTable>(`/classes/${classId}/mastery-table`),
  learningCurve: (studentId: string, days = 30, classId?: string, courseId?: string) =>
    get<LearningCurve>(`/students/${studentId}/learning-curve`, { days, class_id: classId, course_id: courseId }),
  gradeSummary: (classId: string) => get<GradeSummary>(`/classes/${classId}/grade-summary`),
  importArchive: (classId: string, csv: string) =>
    post<LearningArchive & { imported: number; skipped: number }>('/import', { class_id: classId, csv }),
  archives: (classId: string) => get<LearningArchive[]>(`/classes/${classId}/learning-archives`),
  downloadArchive: (classId: string, archiveId: string) =>
    download(`/classes/${classId}/learning-archives/${archiveId}.csv`, `ktrack-archive-${archiveId}.csv`),
}
