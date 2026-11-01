import { get, post, put } from './http'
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
  history: (studentId: string, page = 1, size = 10) =>
    get<Page<AttemptHistoryItem>>(`/students/${studentId}/attempts`, { page, size }),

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
