import { del, get, post, put } from './http'
import type {
  DifficultyQuota,
  Page,
  PaperDetail,
  Question,
  QuestionPayload,
  QuestionStats,
  TestPaper,
} from './types'

export interface QuestionQuery {
  page?: number
  size?: number
  course_id?: string
  knowledge_id?: string
  difficulty?: number
  question_type?: string
  status?: string
  keyword?: string
}

export interface GenerateResult {
  questions: { question: Question; score: number }[]
  total_score: number
}

export interface ImportReport {
  created: number
  failed: { row: number; message: string }[]
}

export const questionApi = {
  list: (query: QuestionQuery = {}) => get<Page<Question>>('/questions', { ...query }),
  detail: (id: string) => get<Question>(`/questions/${id}`),
  create: (payload: QuestionPayload) => post<Question>('/questions', payload),
  update: (id: string, payload: Partial<QuestionPayload>) =>
    put<Question>(`/questions/${id}`, payload),
  remove: (id: string) => del<{ ok: boolean }>(`/questions/${id}`),
  stats: (knowledgeId?: string) =>
    get<QuestionStats>('/questions/stats', { knowledge_id: knowledgeId }),
  importRows: (rows: Record<string, unknown>[]) =>
    post<ImportReport>('/questions/import', { rows }),

  generate: (payload: { course_id: string; knowledge_ids: string[]; quotas: DifficultyQuota[] }) =>
    post<GenerateResult>('/tests/generate', payload),
  savePaper: (payload: { course_id: string; title: string; question_ids: string[]; score: number }) =>
    post<TestPaper>('/tests', payload),
  papers: (courseId?: string) => get<TestPaper[]>('/tests', { course_id: courseId }),
  paper: (id: string) => get<PaperDetail>(`/tests/${id}`),
  publish: (id: string) => post<TestPaper>(`/tests/${id}/publish`, {}),
}
