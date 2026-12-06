import { del, get, post, put } from './http'
import type {
  CourseTracingConfig,
  DraftCreatePayload,
  DraftDiff,
  DraftPreviewResult,
  DraftSyncPayload,
  DraftSyncResult,
  DraftUpdatePayload,
  M4Page,
  OfficialAttemptHistoryItem,
  OfficialAttemptResult,
  PublicationCreatePayload,
  PublicationCreated,
  PublicationDetail,
  PublicationResults,
  PublicationSummary,
  QuestionApproveResult,
  QuestionRequestBaseline,
  QuestionRequestCreateResult,
  QuestionRequestDetail,
  QuestionRequestPayload,
  QuestionRequestSummary,
  QuestionVersionList,
  RebuildPayload,
  RebuildResult,
  StudentPublicationDetail,
  StudentPublicationSummary,
  TestDraftDetail,
  TestDraftSummary,
  TracingReplay,
  AttemptSubmitPayload,
} from './m4Types'

export interface QuestionRequestQuery {
  course_id: string
  status?: string
  page?: number
  page_size?: number
}

export interface TestDraftQuery {
  course_id: string
  status?: string
  page?: number
  page_size?: number
}

export interface PublicationQuery {
  course_id: string
  status?: string
  page?: number
  page_size?: number
}

export const questionRequestApi = {
  list: (query: QuestionRequestQuery) =>
    get<M4Page<QuestionRequestSummary>>('/question-requests', { ...query }),
  detail: (id: string) => get<QuestionRequestDetail>(`/question-requests/${id}`),
  create: (payload: QuestionRequestPayload) =>
    post<QuestionRequestCreateResult>('/question-requests', payload),
  baseline: (questionId: string) =>
    get<QuestionRequestBaseline>(`/questions/${questionId}/request-baseline`),
  approve: (id: string) => post<QuestionApproveResult>(`/question-requests/${id}/approve`),
  reject: (id: string, reason: string) =>
    post<QuestionRequestDetail>(`/question-requests/${id}/reject`, { reason }),
  withdraw: (id: string) => post<QuestionRequestDetail>(`/question-requests/${id}/withdraw`),
  versions: (questionId: string) =>
    get<QuestionVersionList>(`/questions/${questionId}/versions`),
}

export const testDraftApi = {
  preview: (payload: { course_id: string; quota_spec: unknown }) =>
    post<DraftPreviewResult>('/test-drafts/preview', payload),
  create: (payload: DraftCreatePayload) => post<TestDraftDetail>('/test-drafts', payload),
  list: (query: TestDraftQuery) => get<M4Page<TestDraftSummary>>('/test-drafts', { ...query }),
  detail: (id: string) => get<TestDraftDetail>(`/test-drafts/${id}`),
  update: (id: string, payload: DraftUpdatePayload) =>
    put<TestDraftDetail>(`/test-drafts/${id}`, payload),
  remove: (id: string) => del<void>(`/test-drafts/${id}`),
  removeItem: (draftId: string, itemId: string) =>
    del<void>(`/test-drafts/${draftId}/items/${itemId}`),
  diff: (id: string) => get<DraftDiff>(`/test-drafts/${id}/diff`),
  sync: (id: string, payload: DraftSyncPayload) =>
    post<DraftSyncResult>(`/test-drafts/${id}/sync`, payload),
}

export const publicationApi = {
  create: (payload: PublicationCreatePayload) =>
    post<PublicationCreated>('/publications', payload),
  list: (query: PublicationQuery) =>
    get<M4Page<PublicationSummary>>('/publications', { ...query }),
  detail: (id: string) => get<PublicationDetail>(`/publications/${id}`),
  end: (id: string) => post<{ ended_at: string }>(`/publications/${id}/end`),
  results: (id: string, classId: string, page = 1, pageSize = 20) =>
    get<PublicationResults>(`/publications/${id}/results`, {
      class_id: classId,
      page,
      page_size: pageSize,
    }),
}

export const studentPublicationApi = {
  list: (page = 1, pageSize = 20, signal?: AbortSignal, courseId?: string) =>
    get<M4Page<StudentPublicationSummary>>('/student/publications', {
      page,
      page_size: pageSize,
      course_id: courseId,
    }, signal),
  detail: (id: string) => get<StudentPublicationDetail>(`/student/publications/${id}`),
}

export const officialAttemptApi = {
  submit: (payload: AttemptSubmitPayload) => post<OfficialAttemptResult>('/attempts', payload),
  result: (attemptId: string) => get<OfficialAttemptResult>(`/attempts/${attemptId}`),
  history: (studentId: string, page = 1, pageSize = 20, courseId?: string) =>
    get<M4Page<OfficialAttemptHistoryItem>>(`/students/${studentId}/attempts`, {
      page,
      page_size: pageSize,
      course_id: courseId,
    }),
}

export const tracingApi = {
  config: (courseId: string) =>
    get<CourseTracingConfig>(`/courses/${courseId}/knowledge-tracing/config`),
  updateConfig: (courseId: string, payload: { params: CourseTracingConfig['params']; expected_version?: number }) =>
    put<CourseTracingConfig>(`/courses/${courseId}/knowledge-tracing/config`, payload),
  replay: (studentId: string, courseId: string) =>
    get<TracingReplay>('/knowledge-tracing/replay', {
      student_id: studentId,
      course_id: courseId,
    }),
  rebuild: (payload: RebuildPayload) =>
    post<RebuildResult>('/knowledge-tracing/rebuild', payload),
}
