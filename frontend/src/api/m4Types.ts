import type { Page, QuestionType } from './types'

export type QuestionRequestType = 'create' | 'update' | 'delete' | 'set_status' | 'import_batch'

export type QuestionRequestStatus = 'pending' | 'approved' | 'rejected' | 'withdrawn'

export interface QuestionRequestDraft {
  code: string
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  correct_answer: Record<string, unknown>
  difficulty: number
  knowledge_point_id: string
}

export interface QuestionRequestBaseline extends QuestionRequestDraft {
  id: string
  course_id: string
  content_hash: string
}

export interface QuestionRequestCreate {
  course_id: string
  request_type: 'create' | 'update' | 'delete' | 'set_status'
  target_question_id?: string
  base_version_no?: number
  base_content_hash?: string
  payload?: QuestionRequestDraft
}

export interface QuestionImportRequest {
  course_id: string
  request_type: 'import_batch'
  payload: {
    rows: QuestionRequestDraft[]
    row_count: number
    content_hash?: string
  }
}

export type QuestionRequestPayload = QuestionRequestCreate | QuestionImportRequest

export interface QuestionRequestSummary {
  id: string
  course_id: string
  request_type: QuestionRequestType
  status: QuestionRequestStatus
  target_question_id: string | null
  base_version_no: number | null
  base_content_hash: string | null
  created_at: string
  updated_at?: string
  reviewer_id?: string | null
  reviewed_at?: string | null
  reject_reason?: string | null
  result_question_id?: string | null
}

export interface QuestionRequestDetail extends QuestionRequestSummary {
  payload: Record<string, unknown>
  requester?: { id: string; display_name: string }
  reviewer?: { id: string; display_name: string } | null
}

export interface QuestionRequestCreateResult {
  id: string
  status: QuestionRequestStatus
  request_type: QuestionRequestType
  course_id: string
  created_at: string
  row_count?: number
  content_hash?: string
}

export interface QuestionApproveResult {
  request_id: string
  status: 'approved'
  result_question_id?: string
  result_version_no?: number
  question_content_hash?: string
  question_status?: string
  created_question_ids?: string[]
  created_count?: number
}

export interface QuestionVersionItem {
  version_no: number
  changed_fields: string[]
  content_hash: string
  created_at: string
  created_by: string
  source_request_id: string | null
}

export interface QuestionVersionList {
  question_id: string
  items: QuestionVersionItem[]
}

export interface Quota {
  difficulty: number
  count: number
}

export interface QuotaGroup {
  knowledge_point_id: string
  quotas: Quota[]
}

export interface QuotaSpec {
  groups: QuotaGroup[]
}

export interface DraftPreviewItem {
  source_question_id: string
  source_version_no: number | null
  content_hash: string
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  difficulty: number
}

export interface QuotaShortfall {
  group_index: number
  knowledge_point_id: string
  difficulty: number
  required: number
  available: number
}

export interface DraftPreviewResult {
  items: DraftPreviewItem[]
  total_count: number
  conflict_reason: string | null
  shortfalls: QuotaShortfall[]
}

export interface DraftCreateItem {
  source_question_id: string
  expected_content_hash: string
  score: string
}

export interface DraftCreatePayload {
  course_id: string
  title: string
  quota_spec: QuotaSpec
  items: DraftCreateItem[]
}

export interface DraftUpdatePayload {
  title?: string
  quota_spec?: QuotaSpec
  items?: DraftCreateItem[]
  expected_revision: number
}

export interface TestDraftSummary {
  id: string
  course_id: string
  title: string
  status: 'draft' | 'published' | 'archived'
  revision: number
  question_count: number
  total_score: string
  created_at?: string
  updated_at?: string
  publication_id?: string | null
}

export interface TestDraftItem {
  item_id: string
  position: number
  source_question_id: string
  base_version_no: number | null
  base_content_hash: string
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  correct_answer: Record<string, unknown>
  difficulty: number
  knowledge_point_id: string
  score: string
}

export interface TestDraftDetail extends TestDraftSummary {
  quota_spec: QuotaSpec
  items: TestDraftItem[]
}

export interface DraftDiffContent {
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  correct_answer: Record<string, unknown>
  difficulty: number
  knowledge_point_id: string
  version_no: number | null
}

export interface DraftDiffItem {
  item_id: string
  position: number
  source_question_id: string
  kind: 'unchanged' | 'changed' | 'retired' | 'deleted' | 'missing_version'
  changed_fields: string[]
  base: DraftDiffContent
  current: DraftDiffContent
}

export interface DraftDiff {
  draft_id: string
  revision: number
  has_changes: boolean
  items: DraftDiffItem[]
}

export interface DraftSyncPayload {
  expected_revision: number
  resolution: 'refresh'
  item_ids?: string[]
}

export interface DraftSyncResult {
  draft_id: string
  revision: number
  resolution: 'refresh'
  affected_count: number
}

export interface PublicationTarget {
  class_id: string
  class_name: string
}

export interface PublicationCreatePayload {
  draft_id: string
  expected_revision: number
  class_ids: string[]
}

export interface PublicationCreated {
  id: string
  course_id: string
  version_no: number
  question_count: number
  total_score: string
  grading_version: string
  content_hash: string
  published_at: string
  targets: PublicationTarget[]
}

export interface PublicationSummary {
  ended_at?: string | null
  id: string
  course_id?: string
  title: string
  version_no: number
  question_count: number
  total_score: string
  published_at: string
  target_count: number
}

export interface PublicationDetailItem {
  item_id: string
  position: number
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  correct_answer: Record<string, unknown>
  knowledge_point_id: string
  difficulty: number
  score: string
}

export interface PublicationDetail extends PublicationSummary {
  can_end?: boolean
  publisher: { id: string; display_name: string }
  grading_version: string
  targets: PublicationTarget[]
  items: PublicationDetailItem[]
}

export interface StudentPublicationSummary {
  ended_at?: string | null
  publication_id: string
  title: string
  course_id: string
  version_no: number
  published_at: string
  question_count: number
  total_score: string
  submitted: boolean
  can_submit: boolean
}

export interface StudentPublicationItem {
  item_id: string
  position: number
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  score: string
}

export interface StudentPublicationDetail extends StudentPublicationSummary {
  items: StudentPublicationItem[]
}

export interface AttemptAnswer {
  item_id: string
  answer: Record<string, unknown> | null
}

export interface AttemptSubmitPayload {
  publication_id: string
  idempotency_key: string
  answers: AttemptAnswer[]
}

export interface OfficialAttemptItem {
  item_id: string
  position: number
  question_type?: QuestionType
  stem?: string
  options?: { choices: string[] } | null
  answer?: Record<string, unknown> | null
  correct_answer?: Record<string, unknown>
  explanation?: string | null
  status: 'correct' | 'incorrect' | 'unanswered'
  score: string
  max_score?: string
}

export interface OfficialAttemptResult {
  attempt_id: string
  publication_id: string
  course_id?: string
  title?: string
  total_score: string
  submitted_at: string
  items: OfficialAttemptItem[]
}

export interface OfficialAttemptHistoryItem {
  attempt_id: string
  publication_id: string
  course_id: string
  title: string
  total_score: string
  max_score: string
  question_count: number
  correct_count: number
  submitted_at: string
}

export interface PublicationResultRow {
  student_id: string
  display_name: string
  attempt_id: string | null
  total_score: string | null
  submitted_at: string | null
}

export interface PublicationResults {
  publication_id: string
  class_id: string
  items: PublicationResultRow[]
  total: number
  page: number
  page_size: number
}

export interface CourseTracingConfig {
  course_id: string
  course_name?: string
  parameter_version_id: string
  version: number
  params: {
    p_init: number
    p_learn: number
    p_guess: number
    p_slip: number
    p_forget: number
  }
  effective_at: string
}

export interface TracingEvent {
  attempt_id: string
  item_id: string
  position: number
  correct: boolean
  parameter_version_id: string
  algorithm_version: string
  mastery: string
}

export interface TracingReplayItem {
  knowledge_point_id: string
  events: TracingEvent[]
}

export interface TracingReplay {
  student_id: string
  course_id: string
  items: TracingReplayItem[]
}

export interface RebuildPayload {
  course_id: string
  student_id: string
}

export interface RebuildResult {
  course_id: string
  student_id: string
  status: string
  event_count: number
}

export type M4Page<T> = Page<T>
