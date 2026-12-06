import { get, isMockMode, post, put } from './http'
import { officialAttemptApi } from './m4'
import type {
  AttemptHistoryItem,
  AttemptResult,
  Page,
  ReplayResult,
  SubmitAttemptPayload,
  TracingConfig,
  TracingPoint,
} from './types'

export const attemptApi = {
  submit: (payload: SubmitAttemptPayload) => post<AttemptResult>('/attempts', payload),
  result: (attemptId: string) => get<AttemptResult>(`/attempts/${attemptId}`),
  history: async (studentId: string, page = 1, size = 10, courseId?: string): Promise<Page<AttemptHistoryItem>> => {
    if (isMockMode) {
      return get<Page<AttemptHistoryItem>>(`/students/${studentId}/attempts`, { page, size, course_id: courseId })
    }
    const history = await officialAttemptApi.history(studentId, page, size, courseId)
    return {
      ...history,
      items: history.items.map((item) => ({
        id: item.attempt_id,
        test_id: item.publication_id,
        test_title: item.title,
        score: item.total_score,
        total_score: item.max_score,
        accuracy: item.question_count ? item.correct_count / item.question_count : 0,
        submitted_at: item.submitted_at,
      })),
    }
  },

  replay: (observations: number[][]) =>
    post<ReplayResult>('/analytics/replay', { observations }),

  config: (courseId: string) =>
    get<TracingConfig>('/knowledge-tracing/config', { course_id: courseId }),
  updateConfig: (payload: Partial<TracingConfig> & { course_id: string }) =>
    put<TracingConfig>('/knowledge-tracing/config', payload),
  rebuild: () => post<{ rebuilt_students: number; rebuilt_snapshots: number; idempotent: boolean }>(
    '/knowledge-tracing/rebuild',
    {},
  ),
  series: (studentId: string, knowledgeId: string, days = 30) =>
    get<{ student_id: string; knowledge_id: string; knowledge_name: string; points: TracingPoint[] }>(
      '/knowledge-tracing/replay',
      { student_id: studentId, knowledge_id: knowledgeId, days },
    ),
}
