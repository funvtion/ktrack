import type {
  CauseCode,
  MasteryLevel,
  QuestionType,
  Role,
} from '@/api/types'

/** 掌握度分档阈值：与 backend/src/ktrack/engine/mastery.py 的 LEVEL_THRESHOLDS 一致 */
export const LEVEL_THRESHOLDS: { min: number; level: MasteryLevel }[] = [
  { min: 0.8, level: '熟练' },
  { min: 0.6, level: '基本掌握' },
  { min: 0.4, level: '不稳定' },
  { min: 0, level: '未掌握' },
]

export function classifyMastery(p: number): MasteryLevel {
  for (const row of LEVEL_THRESHOLDS) {
    if (p >= row.min) return row.level
  }
  return '未掌握'
}

export const levelColor: Record<MasteryLevel, string> = {
  熟练: '#22c55e',
  基本掌握: '#2f6bff',
  不稳定: '#f59e0b',
  未掌握: '#ef4444',
}

export function masteryColor(p: number | null): string {
  if (p === null) return '#c7cedb'
  return levelColor[classifyMastery(p)]
}

export const roleLabel: Record<Role, string> = {
  student: '学生',
  teacher: '教师',
  admin: '管理员',
}

export const roleTagType: Record<Role, 'success' | 'primary' | 'danger'> = {
  student: 'success',
  teacher: 'primary',
  admin: 'danger',
}

export const roleOptions: { value: Role; label: string }[] = (
  Object.keys(roleLabel) as Role[]
).map((value) => ({ value, label: roleLabel[value] }))

export const questionTypeLabel: Record<QuestionType, string> = {
  single_choice: '单选题',
  multiple_choice: '多选题',
  true_false: '判断题',
  fill_blank: '填空题',
}

/** 与 backend/src/ktrack/services/llm.py 的 CAUSE_LABELS 一致 */
export const causeLabel: Record<CauseCode, string> = {
  unmastered: '概念未掌握',
  prerequisite_gap: '前驱知识缺失',
  slip: '会而出错（粗心）',
  lucky_guess: '猜对但未掌握',
  trap: '落入题目陷阱',
  calculation: '计算错误',
  reading: '审题错误',
}

export const causeOptions: { value: CauseCode; label: string }[] = (
  Object.keys(causeLabel) as CauseCode[]
).map((value) => ({ value, label: causeLabel[value] }))

export const questionTypeOptions: { value: QuestionType; label: string }[] = (
  Object.keys(questionTypeLabel) as QuestionType[]
).map((value) => ({ value, label: questionTypeLabel[value] }))

export function percent(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function fixed(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return value.toFixed(digits)
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date)
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value))
}

/** 把后端 detail 字段渲染成用户可读文本 */
export function readableError(error: unknown): string {
  if (!error) return '未知错误'
  if (typeof error === 'string') return error
  if (error instanceof Error) return error.message
  return '请求失败，请稍后重试'
}
