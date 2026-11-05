/**
 * 题库 / 组卷 API（M3）。
 *
 * 这里是「UI 模型 ↔ 后端契约」的唯一转换层（C-02）：
 * - UI 用 { key, text } 渲染选项，后端 options 是 { choices: string[] }；
 * - UI 答案是 key/keys/value/text，后端是 choice/choices/answer/text；
 * - 分页字段是 page_size，统计参数是 knowledge_point_id。
 * 页面只使用本文件导出的 UI 类型，不直接拼后端字段。
 */

import { del, get, http, post, put } from './http'
import type {
  DifficultyQuota,
  Page,
  PaperDetail,
  Question,
  QuestionOption,
  QuestionPayload,
  QuestionStats,
  QuestionType,
  QuestionUpdatePayload,
  TestPaper,
} from './types'

/* ------------------------------ 后端 DTO ------------------------------ */

interface ApiQuestion {
  id: string
  course_id: string
  knowledge_point_id: string
  code: string
  question_type: QuestionType
  stem: string
  options: { choices?: string[] } | null
  correct_answer: Record<string, unknown>
  difficulty: number
  status: Question['status']
  created_at: string
}

interface ApiQuestionPage {
  items: ApiQuestion[]
  total: number
  page: number
  page_size: number
}

export interface GeneratedQuestion {
  id: string
  code: string
  question_type: QuestionType
  stem: string
  options: { choices?: string[] } | null
  difficulty: number
}

export interface GenerateResult {
  questions: GeneratedQuestion[]
  total_count: number
  conflict_reason: string | null
}

export interface SavedTest {
  id: string
  title: string
  total_score: number
  question_count: number
  status: string
}

export interface ImportReport {
  total: number
  created: number
  errors: { row: number; error: string }[]
}

/* ------------------------------ UI → 后端 ------------------------------ */

function optionLine(option: QuestionOption): string {
  return option.raw ?? `${option.key}. ${option.text.trim()}`
}

export function toApiOptions(options: QuestionOption[]): { choices: string[] } | null {
  const filled = options.filter((option) => option.text.trim())
  if (!filled.length) return null
  return { choices: filled.map(optionLine) }
}

export interface QuestionDraft {
  course_id: string
  knowledge_point_id: string
  code: string
  question_type: QuestionType
  stem: string
  difficulty: number
  options: QuestionOption[]
  answerKey?: string
  answerKeys?: string[]
  answerBool?: boolean
  answerText?: string
}

function toApiAnswer(draft: QuestionDraft): Record<string, unknown> {
  const findLine = (key: string): string => {
    const option = draft.options.find((item) => item.key === key)
    return option ? optionLine(option) : key
  }
  if (draft.question_type === 'single_choice') {
    return { choice: findLine(draft.answerKey ?? '') }
  }
  if (draft.question_type === 'multiple_choice') {
    return { choices: (draft.answerKeys ?? []).map(findLine) }
  }
  if (draft.question_type === 'true_false') {
    return { answer: Boolean(draft.answerBool) }
  }
  return { text: (draft.answerText ?? '').trim() }
}

function toPayload(draft: QuestionDraft): QuestionPayload {
  return {
    course_id: draft.course_id,
    knowledge_point_id: draft.knowledge_point_id,
    code: draft.code.trim().toUpperCase(),
    question_type: draft.question_type,
    stem: draft.stem.trim(),
    difficulty: draft.difficulty,
    options:
      draft.question_type === 'fill_blank' || draft.question_type === 'true_false'
        ? null
        : toApiOptions(draft.options),
    correct_answer: toApiAnswer(draft),
  }
}

/* ------------------------------ 后端 → UI ------------------------------ */

function fromApiOptions(options: { choices?: string[] } | null): QuestionOption[] | null {
  const choices = options?.choices ?? []
  if (!choices.length) return null
  return choices.map((line, index) => {
    const matched = /^([A-Za-z])[.、)]\s*(.*)$/.exec(line)
    return matched
      ? { key: matched[1].toUpperCase(), text: matched[2], raw: line }
      : { key: String.fromCharCode(65 + index), text: line, raw: line }
  })
}

function keyOfChoice(value: unknown, options: QuestionOption[] | null): string {
  const line = String(value ?? '')
  const matched = (options ?? []).find((option) => optionLine(option) === line || option.text === line)
  if (matched) return matched.key
  const letter = /^([A-Za-z])[.、)]/.exec(line)
  if (letter) return letter[1].toUpperCase()
  return ''
}

function fromApiAnswer(
  questionType: QuestionType,
  answer: Record<string, unknown>,
  options: QuestionOption[] | null,
): Record<string, unknown> {
  if (questionType === 'single_choice') {
    return { key: keyOfChoice(answer.choice, options) }
  }
  if (questionType === 'multiple_choice') {
    const values = Array.isArray(answer.choices) ? (answer.choices as unknown[]) : []
    return { keys: values.map((value) => keyOfChoice(value, options)).filter(Boolean) }
  }
  if (questionType === 'true_false') {
    return { value: answer.answer === true }
  }
  return { text: String(answer.text ?? '') }
}

export function fromApiQuestion(dto: ApiQuestion): Question {
  const options = fromApiOptions(dto.options)
  return {
    id: dto.id,
    course_id: dto.course_id,
    knowledge_point_id: dto.knowledge_point_id,
    code: dto.code,
    question_type: dto.question_type,
    stem: dto.stem,
    options,
    correct_answer: fromApiAnswer(dto.question_type, dto.correct_answer, options),
    difficulty: dto.difficulty,
    status: dto.status,
    created_at: dto.created_at,
  }
}

/* ------------------------------ 对外方法 ------------------------------ */

export interface QuestionQuery {
  page?: number
  page_size?: number
  course_id?: string
  knowledge_point_id?: string
  difficulty?: number
  question_type?: string
  status?: string
  code?: string
}

export const questionApi = {
  list: async (query: QuestionQuery = {}): Promise<Page<Question>> => {
    const data = await get<ApiQuestionPage>('/questions', { ...query })
    return {
      items: data.items.map(fromApiQuestion),
      total: data.total,
      page: data.page,
      page_size: data.page_size,
    }
  },

  /** 后端没有 GET /questions/{id}，编辑页用 code 精确回查（C-02） */
  find: async (courseId: string, code: string): Promise<Question | null> => {
    const page = await questionApi.list({ course_id: courseId, code, page_size: 50 })
    return page.items.find((item) => item.code === code) ?? page.items[0] ?? null
  },

  create: (draft: QuestionDraft) =>
    post<ApiQuestion>('/questions', toPayload(draft)).then(fromApiQuestion),

  update: (id: string, draft: QuestionDraft) => {
    const payload: QuestionUpdatePayload = toPayload(draft)
    return put<ApiQuestion>(`/questions/${id}`, payload).then(fromApiQuestion)
  },

  setStatus: (id: string, status: 'published' | 'retired') =>
    http
      .patch<ApiQuestion>(`/questions/${id}/status`, { status })
      .then((res) => fromApiQuestion(res.data)),

  remove: (id: string) => del<void>(`/questions/${id}`),

  stats: (knowledgePointId: string) =>
    get<QuestionStats>('/questions/stats', { knowledge_point_id: knowledgePointId }),

  /** multipart：file + course_id（C-02） */
  importFile: (file: File, courseId: string) => {
    const form = new FormData()
    form.append('file', file)
    form.append('course_id', courseId)
    return post<ImportReport>('/questions/import', form)
  },

  /** 单知识点组卷；无解时后端返回 200 + conflict_reason（BR-11） */
  generate: (knowledgePointId: string, quotas: DifficultyQuota[]) =>
    post<GenerateResult>('/tests/generate', {
      knowledge_point_id: knowledgePointId,
      difficulty_quotas: quotas,
    }),

  /** 保存试卷：整卷总分，每题分值由后端均摊（C-02） */
  savePaper: (payload: { title: string; question_ids: string[]; total_score: number }) =>
    post<SavedTest>('/tests', payload),

  /** 原型：后端暂无试卷详情接口，练习页仍走 Mock */
  paper: (id: string) => get<PaperDetail>(`/tests/${id}`),

  /** 后端暂无 GET /tests；列表仅用于 Mock 原型演示，见 README「已知限制」 */
  papers: (courseId?: string) => get<TestPaper[]>('/tests', { course_id: courseId }),
  publish: (id: string) => post<TestPaper>(`/tests/${id}/publish`, {}),
}
