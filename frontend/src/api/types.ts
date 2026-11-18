/**
 * 前后端共享的类型契约。
 *
 * 字段命名与需求池（requirements/需求池.md）中的接口描述、以及
 * backend/src/ktrack/db/models.py 的 ORM 列名保持一致：一律 snake_case。
 * 后端接口一旦冻结，本文件应成为唯一改动点，页面不直接拼字段名。
 */

export type Role = 'student' | 'teacher' | 'admin'

export type QuestionType = 'single_choice' | 'multiple_choice' | 'true_false' | 'fill_blank'

export type QuestionStatus = 'draft' | 'published' | 'retired'

export type PaperStatus = 'draft' | 'published' | 'retired'

export type WrongStatus = 'open' | 'corrected'

/** 与 backend/src/ktrack/services/llm.py 的 CAUSE_LABELS 一一对应 */
export type CauseCode = 'unmastered' | 'prerequisite_gap' | 'slip' | 'lucky_guess' | 'trap'

export type MasteryLevel = '熟练' | '基本掌握' | '不稳定' | '未掌握'

export type ProviderName = 'template' | 'cassette' | 'openai'

export interface PageQuery {
  page?: number
  page_size?: number
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

/* ------------------------------ 身份与班级 ------------------------------ */

export interface User {
  id: string
  username: string
  display_name: string
  roles: Role[]
  /** 后端 UserOut 不返回这两个字段，仅 Mock/管理端列表额外提供 */
  is_active?: boolean
  created_at?: string
}

export interface ClassBrief {
  id: string
  name: string
  course_id: string
  course_name: string
}

export interface SessionUser extends User {
  classes: ClassBrief[]
}

export interface LoginPayload {
  username: string
  password: string
}

export interface RegisterPayload {
  username: string
  password: string
  display_name: string
}

/** 后端 POST /auth/login 与 /auth/refresh 只返回令牌，不含用户资料（C-01） */
export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type: 'bearer'
}

/** 后端 POST /auth/register 返回 UserOut（含 classes），不签发令牌（C-01） */
export type RegisterResult = SessionUser

export interface ClassGroup {
  id: string
  course_id: string
  course_name: string
  teacher_id: string
  teacher_name: string
  name: string
  member_count: number
  created_at: string
}

export interface InviteCode {
  code: string
  class_id: string
  class_name: string
  expires_at: string
  is_active: boolean
}

export interface ClassMember {
  user_id: string
  username: string
  display_name: string
  joined_at: string
  avg_mastery: number | null
}

/* ------------------------------ 课程与知识点 ------------------------------ */

export interface Course {
  id: string
  code: string
  name: string
  semester: string
  owner_id: string
  owner_name: string
  knowledge_count: number
  question_count: number
  class_count: number
  created_at: string
}

export interface KnowledgePoint {
  id: string
  course_id: string
  parent_id: string | null
  code: string
  name: string
  description: string
  sort_order: number
  /** 当前学生在该知识点上的掌握度；教师视角为 null */
  mastery: number | null
}

export interface KnowledgeNode extends KnowledgePoint {
  children: KnowledgeNode[]
}

export interface PrerequisiteEdge {
  knowledge_id: string
  knowledge_name: string
  prerequisite_id: string
  prerequisite_name: string
}

/** 与后端 `PrerequisiteOut` 对齐：新增前驱关系成功（201 Created） */
export interface PrerequisiteRelation {
  course_id: string
  knowledge_point_id: string
  prerequisite_id: string
}

/** 后端 M2 写接口的稳定业务码（`backend/src/ktrack/api/prerequisites.py`） */
export type M2ErrorCode =
  | 'invalid_format'
  | 'unauthorized'
  | 'forbidden'
  | 'missing_node'
  | 'cross_course'
  | 'duplicate_relation'
  | 'prerequisite_cycle'

/** 与后端 `M2ErrorDetails` 对齐：字段均可选，无附加信息时 `details` 为空对象 */
export interface M2ErrorDetails {
  /** 成环时闭合节点 ID 路径，首尾相同，例如 `[B, A, B]`（自环为 `[B, B]`） */
  cycle_path?: string[]
  /** `invalid_format` 时为 FastAPI 校验错误数组 */
  errors?: {
    loc?: (string | number)[]
    msg?: string
    type?: string
    [key: string]: unknown
  }[]
  /** 为后续批量/CSV 写入错误预留：出错行号 */
  line?: number
  /** 为后续批量/CSV 写入错误预留：拒绝原因 */
  reason?: string
  /**
   * 批量写入的出错边下标（0 起）。
   * 业务校验错误必带准确下标；数据库主键兜底冲突无法定位到具体边时为 null。
   */
  edge_index?: number | null
}

/** 与后端 `M2ErrorBody` 对齐 */
export interface M2ErrorBody {
  code: M2ErrorCode
  message: string
  details: M2ErrorDetails
}

/** 与后端 `M2ErrorOut` 对齐：M2 路由 401/403/404/409/422 的统一错误包络 */
export interface M2ErrorResponse {
  error: M2ErrorBody
}

/* ------------------------------ 题库与组卷 ------------------------------ */

export interface QuestionOption {
  key: string
  text: string
  /** 后端原始选项字符串；无前缀选项靠它原样回写（C 复审） */
  raw?: string
}

export interface Question {
  id: string
  course_id: string
  knowledge_point_id: string
  /** 后端 QuestionOut 不含知识点名称，由页面用知识点树补全（C-02） */
  knowledge_name?: string
  code: string
  question_type: QuestionType
  stem: string
  /** UI 形态：由 api/questions.ts 与后端 options.choices 互转 */
  options: QuestionOption[] | null
  /** UI 形态：由 api/questions.ts 与后端 choice/choices/answer/text 互转 */
  correct_answer: Record<string, unknown>
  difficulty: number
  status: QuestionStatus
  created_at: string
}

/** 与后端 QuestionIn 对齐的请求体（C-02） */
export interface QuestionPayload {
  course_id: string
  knowledge_point_id: string
  code: string
  question_type: QuestionType
  stem: string
  options: { choices: string[] } | null
  correct_answer: Record<string, unknown>
  difficulty: number
}

/** 与后端 QuestionUpdateIn 对齐：不含 course_id 与 status */
export type QuestionUpdatePayload = Omit<QuestionPayload, 'course_id'>

export interface QuestionStats {
  knowledge_point_id: string
  knowledge_point_name: string
  by_difficulty: Record<string, number>
  by_type: Record<string, number>
}

export interface DifficultyQuota {
  difficulty: number
  count: number
}

/** 与后端 TestGenerateIn 对齐：一个知识点 + 该知识点的难度配额（C-02/C-03） */
export interface GeneratePaperPayload {
  knowledge_point_id: string
  difficulty_quotas: DifficultyQuota[]
}

export interface TestPaper {
  id: string
  course_id: string
  title: string
  status: PaperStatus
  question_count: number
  total_score: number
  created_at: string
}

export interface PaperDetail extends TestPaper {
  questions: PaperQuestion[]
}

export interface PaperQuestion {
  question: Question
  score: number
}

/* ------------------------------ 作答与知识追踪 ------------------------------ */

export interface AnswerItem {
  question_id: string
  /** 统一用字符串数组承载：单选/判断/填空长度 1，多选长度 ≥ 0 */
  answer: string[]
}

export interface SubmitAttemptPayload {
  test_id: string
  /** 幂等键：同一次提交重试时保持不变，服务端据此去重 */
  idempotency_key: string
  items: AnswerItem[]
}

export interface AttemptItemResult {
  question_id: string
  is_correct: boolean
  score: number
  correct_answer: Record<string, unknown>
  stem: string
}

export interface MasteryChange {
  knowledge_id: string
  knowledge_name: string
  before: number
  after: number
  level: MasteryLevel
}

export interface AttemptResult {
  attempt_id: string
  test_id: string
  test_title: string
  score: number
  total_score: number
  accuracy: number
  items: AttemptItemResult[]
  mastery_changes: MasteryChange[]
  wrong_created: number
  submitted_at: string
}

export interface AttemptHistoryItem {
  id: string
  test_id: string
  test_title: string
  score: number
  total_score: number
  accuracy: number
  submitted_at: string
}

export interface MasterySnapshot {
  knowledge_id: string
  knowledge_name: string
  p_know: number
  level: MasteryLevel
  next_p_correct: number
}

export interface TracingPoint {
  date: string
  mastery: number
}

export interface KnowledgeCurve {
  knowledge_id: string
  knowledge_name: string
  points: TracingPoint[]
}

export interface LearningCurve {
  student_id: string
  student_name: string
  overall: TracingPoint[]
  by_knowledge: KnowledgeCurve[]
}

export interface TracingConfig {
  course_id: string
  course_name: string
  p_init: number
  p_learn: number
  p_guess: number
  p_slip: number
  p_forget: number
}

export interface ReplayPayload {
  observations: number[][]
  params?: Partial<TracingConfig>
}

export interface ReplayResult {
  n_students: number
  n_steps: number
  mastery_trajectory: number[][]
  final_mastery: number[]
  next_p_correct: number[]
}

/* ------------------------------ 错题与推荐 ------------------------------ */

export interface WrongQuestion {
  id: string
  question: Question
  knowledge_id: string
  knowledge_name: string
  cause: CauseCode | null
  status: WrongStatus
  wrong_at: string
  mastery: number
  retry_count: number
}

export interface CauseStat {
  cause: CauseCode
  count: number
  ratio: number
}

export interface ErrorStats {
  total: number
  by_cause: CauseStat[]
  by_knowledge: { knowledge_id: string; knowledge_name: string; count: number }[]
}

export interface RecommendItem {
  question: Question
  knowledge_id: string
  knowledge_name: string
  mastery: number
  difficulty: number
  reason_code: CauseCode
  reason: string
  provider: ProviderName
  score: number
}

/* ------------------------------ 学情与管理 ------------------------------ */

export interface MasteryTable {
  class_id: string
  class_name: string
  knowledge: { id: string; name: string }[]
  students: { id: string; name: string }[]
  /** mastery 为 null 表示该生在该知识点没有任何作答（界面显示为灰色「无数据」） */
  cells: { student_id: string; knowledge_id: string; mastery: number | null }[]
}

export interface RankingRow {
  rank: number
  student_id: string
  name: string
  average_score: number
  attempts: number
}

export interface GradeSummary {
  class_id: string
  class_name: string
  average_score: number
  pass_rate: number
  student_count: number
  ranking: RankingRow[]
}

export interface AdminStats {
  user_count: number
  student_count: number
  teacher_count: number
  admin_count: number
  course_count: number
  question_count: number
  attempt_count: number
  avg_mastery: number
  active_today: number
}

export interface AuditLog {
  id: number
  actor_id: string | null
  actor_name: string
  actor_role: Role | 'system'
  action: string
  object_type: string
  object_id: string | null
  result: 'success' | 'failure'
  detail: string
  created_at: string
}

export interface SystemParams {
  thresholds: { mastered: number; basic: number; unstable: number }
  bkt: { p_init: number; p_learn: number; p_guess: number; p_slip: number; p_forget: number }
  llm_provider: ProviderName
  rate_limit_per_minute: number
}

export interface AdminUser extends User {
  classes: string[]
}

export interface KnowledgeSearchItem extends KnowledgePoint {
  course_name: string
  prerequisites: { id: string; name: string }[]
}
