/**
 * ⚠️ 本地 Mock 数据集（演示用，非真实数据）
 *
 * 存在原因：需求池里 M1–M6 的业务接口尚未在后端实现（当前只有 /healthz 与
 * /api/v1/analytics/replay）。按《团队成员任务分工与执行指南》7.2 的要求，
 * API 未冻结时允许使用"明确标注的本地 mock"，接口一旦冻结必须删除本目录并以真实 API 为准。
 *
 * 关闭方式：.env.development 里设 VITE_USE_MOCK=false，或访问地址加 ?mock=0。
 * 数据来源尽量对齐 backend/src/ktrack/db/seed.py：同一套演示账号、同一门课程、
 * 同一批知识点，避免"前端演示数据"和"数据库种子"两套口径。
 */

import type {
  AttemptResult,
  AuditLog,
  CauseCode,
  ClassGroup,
  Course,
  InviteCode,
  KnowledgePoint,
  Question,
  QuestionType,
  SystemParams,
  TracingConfig,
  User,
  WrongStatus,
} from '../types'

export const DEMO_PASSWORD = 'KTrackDemo123!'

const BASE_TIME = new Date('2026-10-29T20:00:00+08:00').getTime()

export function daysAgo(days: number, hour = 18, minute = 0): string {
  const date = new Date(BASE_TIME - days * 86400000)
  date.setHours(hour, minute, 0, 0)
  return date.toISOString()
}

export interface MockUser extends User {
  password: string
}

export const users: MockUser[] = [
  {
    id: 'u-student',
    username: 'student_demo',
    password: DEMO_PASSWORD,
    display_name: '演示学生',
    roles: ['student'],
    is_active: true,
    created_at: daysAgo(40),
  },
  {
    id: 'u-teacher',
    username: 'teacher_demo',
    password: DEMO_PASSWORD,
    display_name: '演示教师',
    roles: ['teacher'],
    is_active: true,
    created_at: daysAgo(40),
  },
  {
    id: 'u-admin',
    username: 'admin_demo',
    password: DEMO_PASSWORD,
    display_name: '演示管理员',
    roles: ['admin'],
    is_active: true,
    created_at: daysAgo(40),
  },
  {
    id: 'u-s1',
    username: 'lin_xiaoman',
    password: DEMO_PASSWORD,
    display_name: '林小满',
    roles: ['student'],
    is_active: true,
    created_at: daysAgo(38),
  },
  {
    id: 'u-s2',
    username: 'chen_zihang',
    password: DEMO_PASSWORD,
    display_name: '陈子航',
    roles: ['student'],
    is_active: true,
    created_at: daysAgo(37),
  },
  {
    id: 'u-s3',
    username: 'zhou_yutong',
    password: DEMO_PASSWORD,
    display_name: '周雨桐',
    roles: ['student'],
    is_active: true,
    created_at: daysAgo(35),
  },
  {
    id: 'u-s4',
    username: 'wu_yifan',
    password: DEMO_PASSWORD,
    display_name: '吴一帆',
    roles: ['student'],
    is_active: true,
    created_at: daysAgo(30),
  },
  {
    id: 'u-s5',
    username: 'zheng_kexin',
    password: DEMO_PASSWORD,
    display_name: '郑可心',
    roles: ['student'],
    is_active: false,
    created_at: daysAgo(28),
  },
]

export const courses: Course[] = [
  {
    id: 'c-math',
    code: 'MATH-DEMO',
    name: '初中数学演示课',
    semester: '2026-fall',
    owner_id: 'u-teacher',
    owner_name: '演示教师',
    knowledge_count: 8,
    question_count: 17,
    class_count: 2,
    created_at: daysAgo(39),
  },
  {
    id: 'c-func',
    code: 'FUNC-ADV',
    name: '高中函数专题',
    semester: '2026-fall',
    owner_id: 'u-teacher',
    owner_name: '演示教师',
    knowledge_count: 3,
    question_count: 4,
    class_count: 1,
    created_at: daysAgo(20),
  },
]

export const knowledgePoints: KnowledgePoint[] = [
  { id: 'kp-alg', course_id: 'c-math', parent_id: null, code: 'ALG', name: '代数基础', description: '整式、单项式与合并同类项', sort_order: 10, mastery: null },
  { id: 'kp-linear', course_id: 'c-math', parent_id: 'kp-alg', code: 'LINEAR', name: '一元一次方程', description: '等式性质与一元一次方程解法', sort_order: 20, mastery: null },
  { id: 'kp-quad', course_id: 'c-math', parent_id: 'kp-alg', code: 'QUAD', name: '一元二次方程', description: '因式分解、配方法与求根公式', sort_order: 30, mastery: null },
  { id: 'kp-ineq', course_id: 'c-math', parent_id: 'kp-alg', code: 'INEQ', name: '一元一次不等式', description: '不等式性质与解集表示', sort_order: 40, mastery: null },
  { id: 'kp-func', course_id: 'c-math', parent_id: null, code: 'FUNC', name: '函数基础', description: '函数概念、定义域与图像', sort_order: 50, mastery: null },
  { id: 'kp-linear-func', course_id: 'c-math', parent_id: 'kp-func', code: 'LINEAR_FUNC', name: '一次函数', description: '一次函数解析式、斜率与截距', sort_order: 60, mastery: null },
  { id: 'kp-quad-func', course_id: 'c-math', parent_id: 'kp-func', code: 'QUAD_FUNC', name: '二次函数', description: '抛物线顶点、对称轴与最值', sort_order: 70, mastery: null },
  { id: 'kp-ratio', course_id: 'c-math', parent_id: null, code: 'RATIO', name: '比例与相似', description: '比例线段与相似三角形', sort_order: 80, mastery: null },
  { id: 'kp-set', course_id: 'c-func', parent_id: null, code: 'SET', name: '集合', description: '集合表示与运算', sort_order: 10, mastery: null },
  { id: 'kp-func-concept', course_id: 'c-func', parent_id: 'kp-set', code: 'FUNC_CONCEPT', name: '函数概念', description: '映射与函数三要素', sort_order: 20, mastery: null },
  { id: 'kp-monotone', course_id: 'c-func', parent_id: 'kp-func-concept', code: 'MONOTONE', name: '单调性', description: '单调性判定与证明', sort_order: 30, mastery: null },
]

type AnswerShape = Record<string, unknown>

function choice(key: string, options: [string, string][]): { options: { key: string; text: string }[]; correct_answer: AnswerShape } {
  return {
    options: options.map(([k, text]) => ({ key: k, text })),
    correct_answer: { key },
  }
}

interface SeedQuestion {
  id: string
  course_id: string
  knowledge_point_id: string
  code: string
  question_type: QuestionType
  stem: string
  options: { key: string; text: string }[] | null
  correct_answer: AnswerShape
  difficulty: number
  status: 'draft' | 'published' | 'retired'
  created_at: string
}

const rawQuestions: SeedQuestion[] = [
  {
    id: 'q-linear-1', course_id: 'c-math', knowledge_point_id: 'kp-linear', code: 'Q-LINEAR-1',
    question_type: 'single_choice', stem: '方程 2x + 3 = 7 的解是？',
    ...choice('B', [['A', 'x = 1'], ['B', 'x = 2'], ['C', 'x = 3'], ['D', 'x = 4']]),
    difficulty: 1, status: 'published', created_at: daysAgo(36),
  },
  {
    id: 'q-linear-2', course_id: 'c-math', knowledge_point_id: 'kp-linear', code: 'Q-LINEAR-2',
    question_type: 'fill_blank', stem: '若 3x = 12，则 x = ______。',
    options: null, correct_answer: { text: '4' },
    difficulty: 1, status: 'published', created_at: daysAgo(36),
  },
  {
    id: 'q-linear-3', course_id: 'c-math', knowledge_point_id: 'kp-linear', code: 'Q-LINEAR-3',
    question_type: 'true_false', stem: '若 a = b，则 a + c = b + c。',
    options: [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }], correct_answer: { value: true },
    difficulty: 2, status: 'published', created_at: daysAgo(36),
  },
  {
    id: 'q-linear-4', course_id: 'c-math', knowledge_point_id: 'kp-linear', code: 'Q-LINEAR-4',
    question_type: 'single_choice', stem: '方程 5x − 2 = 3x + 4 的解是？',
    ...choice('C', [['A', 'x = 1'], ['B', 'x = 2'], ['C', 'x = 3'], ['D', 'x = 6']]),
    difficulty: 3, status: 'published', created_at: daysAgo(35),
  },
  {
    id: 'q-quad-1', course_id: 'c-math', knowledge_point_id: 'kp-quad', code: 'Q-QUAD-1',
    question_type: 'fill_blank', stem: 'x² = 9 的正根是 ______。',
    options: null, correct_answer: { text: '3' },
    difficulty: 2, status: 'published', created_at: daysAgo(35),
  },
  {
    id: 'q-quad-2', course_id: 'c-math', knowledge_point_id: 'kp-quad', code: 'Q-QUAD-2',
    question_type: 'multiple_choice', stem: '下列各式属于一元二次方程的有？',
    options: [
      { key: 'A', text: 'x² + 2x = 0' },
      { key: 'B', text: '2x + 1 = 0' },
      { key: 'C', text: 'x² − 1 = 0' },
      { key: 'D', text: '3x³ = 1' },
    ],
    correct_answer: { keys: ['A', 'C'] },
    difficulty: 4, status: 'published', created_at: daysAgo(34),
  },
  {
    id: 'q-quad-3', course_id: 'c-math', knowledge_point_id: 'kp-quad', code: 'Q-QUAD-3',
    question_type: 'fill_blank', stem: '方程 x² − 5x + 6 = 0 的两根之和为 ______。',
    options: null, correct_answer: { text: '5' },
    difficulty: 5, status: 'published', created_at: daysAgo(33),
  },
  {
    id: 'q-alg-1', course_id: 'c-math', knowledge_point_id: 'kp-alg', code: 'Q-ALG-1',
    question_type: 'true_false', stem: '同类项可以直接合并系数。',
    options: [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }], correct_answer: { value: true },
    difficulty: 1, status: 'published', created_at: daysAgo(38),
  },
  {
    id: 'q-alg-2', course_id: 'c-math', knowledge_point_id: 'kp-alg', code: 'Q-ALG-2',
    question_type: 'fill_blank', stem: '合并同类项：3a + 2a = ______。',
    options: null, correct_answer: { text: '5a' },
    difficulty: 2, status: 'published', created_at: daysAgo(38),
  },
  {
    id: 'q-alg-3', course_id: 'c-math', knowledge_point_id: 'kp-alg', code: 'Q-ALG-3',
    question_type: 'single_choice', stem: '下列各式中是单项式的是？',
    ...choice('A', [['A', '−3x²y'], ['B', 'x + 1'], ['C', '2/x'], ['D', 'a − b']]),
    difficulty: 2, status: 'published', created_at: daysAgo(37),
  },
  {
    id: 'q-func-1', course_id: 'c-math', knowledge_point_id: 'kp-func', code: 'Q-FUNC-1',
    question_type: 'single_choice', stem: '函数 y = x + 1 在 x = 2 时的函数值是？',
    ...choice('C', [['A', '1'], ['B', '2'], ['C', '3'], ['D', '4']]),
    difficulty: 2, status: 'published', created_at: daysAgo(30),
  },
  {
    id: 'q-func-2', course_id: 'c-math', knowledge_point_id: 'kp-func', code: 'Q-FUNC-2',
    question_type: 'true_false', stem: '函数的定义域是使解析式有意义的自变量取值范围。',
    options: [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }], correct_answer: { value: true },
    difficulty: 2, status: 'published', created_at: daysAgo(29),
  },
  {
    id: 'q-lfunc-1', course_id: 'c-math', knowledge_point_id: 'kp-linear-func', code: 'Q-LFUNC-1',
    question_type: 'fill_blank', stem: '一次函数 y = 2x 中，当 x = 3 时 y = ______。',
    options: null, correct_answer: { text: '6' },
    difficulty: 2, status: 'published', created_at: daysAgo(25),
  },
  {
    id: 'q-lfunc-2', course_id: 'c-math', knowledge_point_id: 'kp-linear-func', code: 'Q-LFUNC-2',
    question_type: 'single_choice', stem: '一次函数 y = 2x + 1 的比例系数（斜率）是？',
    ...choice('B', [['A', '1'], ['B', '2'], ['C', '3'], ['D', '1/2']]),
    difficulty: 3, status: 'published', created_at: daysAgo(24),
  },
  {
    id: 'q-qfunc-1', course_id: 'c-math', knowledge_point_id: 'kp-quad-func', code: 'Q-QFUNC-1',
    question_type: 'single_choice', stem: '抛物线 y = x² 的顶点坐标是？',
    ...choice('A', [['A', '(0, 0)'], ['B', '(1, 0)'], ['C', '(0, 1)'], ['D', '(1, 1)']]),
    difficulty: 3, status: 'published', created_at: daysAgo(22),
  },
  {
    id: 'q-ineq-1', course_id: 'c-math', knowledge_point_id: 'kp-ineq', code: 'Q-INEQ-1',
    question_type: 'single_choice', stem: '不等式 2x > 4 的解集是？',
    ...choice('C', [['A', 'x < 2'], ['B', 'x > 4'], ['C', 'x > 2'], ['D', 'x < 4']]),
    difficulty: 2, status: 'published', created_at: daysAgo(18),
  },
  {
    id: 'q-ratio-1', course_id: 'c-math', knowledge_point_id: 'kp-ratio', code: 'Q-RATIO-1',
    question_type: 'single_choice', stem: '（草稿）相似三角形的对应边之比等于？',
    ...choice('A', [['A', '相似比'], ['B', '相似比的平方'], ['C', '1'], ['D', '无法确定']]),
    difficulty: 3, status: 'draft', created_at: daysAgo(10),
  },
  { id: 'q-set-1', course_id: 'c-func', knowledge_point_id: 'kp-set', code: 'F-SET-1', question_type: 'single_choice', stem: '集合 {1, 2, 3} 的子集个数是？', ...choice('C', [['A', '3'], ['B', '6'], ['C', '8'], ['D', '9']]), difficulty: 3, status: 'published', created_at: daysAgo(19) },
  { id: 'q-set-2', course_id: 'c-func', knowledge_point_id: 'kp-set', code: 'F-SET-2', question_type: 'true_false', stem: '空集是任何集合的子集。', options: [{ key: 'T', text: '正确' }, { key: 'F', text: '错误' }], correct_answer: { value: true }, difficulty: 2, status: 'published', created_at: daysAgo(19) },
  { id: 'q-fc-1', course_id: 'c-func', knowledge_point_id: 'kp-func-concept', code: 'F-FC-1', question_type: 'fill_blank', stem: '函数 f(x) = 2x − 1，则 f(3) = ______。', options: null, correct_answer: { text: '5' }, difficulty: 2, status: 'published', created_at: daysAgo(16) },
  { id: 'q-mono-1', course_id: 'c-func', knowledge_point_id: 'kp-monotone', code: 'F-MONO-1', question_type: 'single_choice', stem: '函数 y = −2x + 1 在其定义域内是？', ...choice('B', [['A', '增函数'], ['B', '减函数'], ['C', '先增后减'], ['D', '不确定']]), difficulty: 4, status: 'published', created_at: daysAgo(14) },
]

export const questions: Question[] = rawQuestions.map((row) => ({
  ...row,
  knowledge_name: knowledgePoints.find((kp) => kp.id === row.knowledge_point_id)?.name ?? '',
}))

export const tests = [
  { id: 't-1', course_id: 'c-math', title: '一元一次方程 · 基础巩固', status: 'published' as const, question_ids: ['q-linear-1', 'q-linear-2', 'q-linear-3', 'q-linear-4', 'q-alg-2'], score: 10, created_at: daysAgo(32) },
  { id: 't-2', course_id: 'c-math', title: '代数与函数 · 综合测评', status: 'published' as const, question_ids: ['q-quad-1', 'q-quad-2', 'q-func-1', 'q-lfunc-1', 'q-lfunc-2', 'q-ineq-1'], score: 10, created_at: daysAgo(21) },
  { id: 't-3', course_id: 'c-math', title: '二次方程 · 拔高训练', status: 'draft' as const, question_ids: ['q-quad-3', 'q-qfunc-1', 'q-quad-2', 'q-alg-3'], score: 15, created_at: daysAgo(6) },
  { id: 't-f1', course_id: 'c-func', title: '集合与函数概念 · 入门', status: 'published' as const, question_ids: ['q-set-1', 'q-set-2', 'q-fc-1', 'q-mono-1'], score: 10, created_at: daysAgo(12) },
]

export const classes: ClassGroup[] = [
  { id: 'cls-1', course_id: 'c-math', course_name: '初中数学演示课', teacher_id: 'u-teacher', teacher_name: '演示教师', name: '演示 1 班', member_count: 6, created_at: daysAgo(38) },
  { id: 'cls-2', course_id: 'c-math', course_name: '初中数学演示课', teacher_id: 'u-teacher', teacher_name: '演示教师', name: '演示 2 班', member_count: 3, created_at: daysAgo(20) },
  { id: 'cls-3', course_id: 'c-func', course_name: '高中函数专题', teacher_id: 'u-teacher', teacher_name: '演示教师', name: '函数专题班', member_count: 2, created_at: daysAgo(18) },
]

export const classMembers: { class_id: string; user_id: string; joined_at: string }[] = [
  { class_id: 'cls-1', user_id: 'u-student', joined_at: daysAgo(36) },
  { class_id: 'cls-1', user_id: 'u-s1', joined_at: daysAgo(35) },
  { class_id: 'cls-1', user_id: 'u-s2', joined_at: daysAgo(35) },
  { class_id: 'cls-1', user_id: 'u-s3', joined_at: daysAgo(34) },
  { class_id: 'cls-1', user_id: 'u-s4', joined_at: daysAgo(30) },
  { class_id: 'cls-1', user_id: 'u-s5', joined_at: daysAgo(28) },
  { class_id: 'cls-2', user_id: 'u-s1', joined_at: daysAgo(19) },
  { class_id: 'cls-2', user_id: 'u-s2', joined_at: daysAgo(19) },
  { class_id: 'cls-2', user_id: 'u-s3', joined_at: daysAgo(18) },
  { class_id: 'cls-3', user_id: 'u-s4', joined_at: daysAgo(17) },
  { class_id: 'cls-3', user_id: 'u-s5', joined_at: daysAgo(17) },
]

export const inviteCodes: InviteCode[] = [
  { code: 'KT2026', class_id: 'cls-1', class_name: '演示 1 班', expires_at: '2099-12-31T00:00:00.000Z', is_active: true },
  { code: 'FUNC88', class_id: 'cls-3', class_name: '函数专题班', expires_at: daysAgo(-30, 23, 59), is_active: true },
]

/** 掌握度：user → knowledge_point → p(know)。null 表示没有任何作答记录 */
export const mastery: Record<string, Record<string, number | null>> = {
  'u-student': {
    'kp-alg': 0.86, 'kp-linear': 0.78, 'kp-quad': 0.46, 'kp-ineq': 0.62,
    'kp-func': 0.71, 'kp-linear-func': 0.58, 'kp-quad-func': 0.31, 'kp-ratio': 0.44,
  },
  'u-s1': {
    'kp-alg': 0.92, 'kp-linear': 0.88, 'kp-quad': 0.74, 'kp-ineq': 0.81,
    'kp-func': 0.86, 'kp-linear-func': 0.79, 'kp-quad-func': 0.66, 'kp-ratio': 0.7,
  },
  'u-s2': {
    'kp-alg': 0.64, 'kp-linear': 0.58, 'kp-quad': 0.35, 'kp-ineq': 0.47,
    'kp-func': 0.52, 'kp-linear-func': 0.41, 'kp-quad-func': 0.22, 'kp-ratio': 0.38,
  },
  'u-s3': {
    'kp-alg': 0.79, 'kp-linear': 0.71, 'kp-quad': 0.62, 'kp-ineq': null,
    'kp-func': 0.68, 'kp-linear-func': 0.63, 'kp-quad-func': null, 'kp-ratio': 0.55,
  },
  'u-s4': {
    'kp-alg': 0.55, 'kp-linear': 0.49, 'kp-quad': 0.28, 'kp-ineq': 0.41,
    'kp-func': 0.37, 'kp-linear-func': 0.33, 'kp-quad-func': 0.19, 'kp-ratio': null,
  },
  'u-s5': {
    'kp-alg': 0.83, 'kp-linear': 0.76, 'kp-quad': 0.69, 'kp-ineq': 0.72,
    'kp-func': 0.8, 'kp-linear-func': null, 'kp-quad-func': 0.58, 'kp-ratio': 0.61,
  },
}

export interface SeedAttempt {
  id: string
  user_id: string
  test_id: string
  test_title: string
  score: number
  total_score: number
  accuracy: number
  submitted_at: string
}

export const attempts: SeedAttempt[] = [
  { id: 'a-1', user_id: 'u-student', test_id: 't-1', test_title: '一元一次方程 · 基础巩固', score: 40, total_score: 50, accuracy: 0.8, submitted_at: daysAgo(26, 19, 12) },
  { id: 'a-2', user_id: 'u-student', test_id: 't-1', test_title: '一元一次方程 · 基础巩固', score: 50, total_score: 50, accuracy: 1, submitted_at: daysAgo(19, 20, 5) },
  { id: 'a-3', user_id: 'u-student', test_id: 't-2', test_title: '代数与函数 · 综合测评', score: 40, total_score: 60, accuracy: 0.667, submitted_at: daysAgo(12, 21, 30) },
  { id: 'a-4', user_id: 'u-student', test_id: 't-2', test_title: '代数与函数 · 综合测评', score: 50, total_score: 60, accuracy: 0.833, submitted_at: daysAgo(6, 19, 45) },
  { id: 'a-5', user_id: 'u-student', test_id: 't-f1', test_title: '集合与函数概念 · 入门', score: 30, total_score: 40, accuracy: 0.75, submitted_at: daysAgo(3, 20, 15) },
  { id: 'a-6', user_id: 'u-s1', test_id: 't-1', test_title: '一元一次方程 · 基础巩固', score: 50, total_score: 50, accuracy: 1, submitted_at: daysAgo(4, 18, 20) },
  { id: 'a-7', user_id: 'u-s2', test_id: 't-1', test_title: '一元一次方程 · 基础巩固', score: 30, total_score: 50, accuracy: 0.6, submitted_at: daysAgo(5, 19, 10) },
  { id: 'a-8', user_id: 'u-s3', test_id: 't-2', test_title: '代数与函数 · 综合测评', score: 40, total_score: 60, accuracy: 0.667, submitted_at: daysAgo(2, 21, 0) },
]

export interface SeedWrong {
  id: string
  user_id: string
  question_id: string
  cause: CauseCode | null
  status: WrongStatus
  wrong_at: string
  retry_count: number
}

export const wrongQuestions: SeedWrong[] = [
  { id: 'w-1', user_id: 'u-student', question_id: 'q-quad-2', cause: 'unmastered', status: 'open', wrong_at: daysAgo(12, 21, 32), retry_count: 0 },
  { id: 'w-2', user_id: 'u-student', question_id: 'q-lfunc-2', cause: 'slip', status: 'open', wrong_at: daysAgo(6, 19, 48), retry_count: 1 },
  { id: 'w-3', user_id: 'u-student', question_id: 'q-qfunc-1', cause: 'prerequisite_gap', status: 'corrected', wrong_at: daysAgo(12, 21, 35), retry_count: 2 },
  { id: 'w-4', user_id: 'u-student', question_id: 'q-ineq-1', cause: 'trap', status: 'open', wrong_at: daysAgo(6, 19, 50), retry_count: 0 },
  { id: 'w-5', user_id: 'u-student', question_id: 'q-quad-3', cause: null, status: 'open', wrong_at: daysAgo(3, 20, 18), retry_count: 0 },
  { id: 'w-6', user_id: 'u-s2', question_id: 'q-linear-4', cause: 'unmastered', status: 'open', wrong_at: daysAgo(5, 19, 12), retry_count: 0 },
]

export const auditLogs: AuditLog[] = [  { id: 12, actor_id: 'u-admin', actor_name: '演示管理员', actor_role: 'admin', action: 'user.role.update', object_type: 'user', object_id: 'u-s4', result: 'success', detail: '角色 student → teacher', created_at: daysAgo(1, 10, 22) },
  { id: 11, actor_id: 'u-teacher', actor_name: '演示教师', actor_role: 'teacher', action: 'test.publish', object_type: 'test', object_id: 't-2', result: 'success', detail: '发布试卷《代数与函数 · 综合测评》', created_at: daysAgo(1, 9, 5) },
  { id: 10, actor_id: 'u-teacher', actor_name: '演示教师', actor_role: 'teacher', action: 'question.import', object_type: 'question', object_id: null, result: 'success', detail: 'CSV 导入 12 条，跳过重复 1 条', created_at: daysAgo(2, 16, 40) },
  { id: 9, actor_id: 'u-admin', actor_name: '演示管理员', actor_role: 'admin', action: 'params.update', object_type: 'system', object_id: null, result: 'success', detail: 'p_learn 0.20 → 0.22', created_at: daysAgo(2, 11, 8) },
  { id: 8, actor_id: 'u-teacher', actor_name: '演示教师', actor_role: 'teacher', action: 'class.create', object_type: 'class', object_id: 'cls-3', result: 'success', detail: '创建班级「函数专题班」', created_at: daysAgo(3, 15, 30) },
  { id: 7, actor_id: 'u-s2', actor_name: '陈子航', actor_role: 'student', action: 'attempt.submit', object_type: 'attempt', object_id: 'a-7', result: 'success', detail: '提交试卷 t-1，得分 30/50', created_at: daysAgo(5, 19, 10) },
  { id: 6, actor_id: 'u-teacher', actor_name: '演示教师', actor_role: 'teacher', action: 'question.delete', object_type: 'question', object_id: 'q-old-3', result: 'failure', detail: '题目已被作答引用，拒绝删除', created_at: daysAgo(6, 14, 2) },
  { id: 5, actor_id: 'u-admin', actor_name: '演示管理员', actor_role: 'admin', action: 'user.disable', object_type: 'user', object_id: 'u-s5', result: 'success', detail: '停用账号 zheng_kexin', created_at: daysAgo(7, 10, 0) },
  { id: 4, actor_id: 'u-student', actor_name: '演示学生', actor_role: 'student', action: 'attempt.submit', object_type: 'attempt', object_id: 'a-4', result: 'success', detail: '提交试卷 t-2，得分 50/60', created_at: daysAgo(6, 19, 46) },
  { id: 3, actor_id: 'u-teacher', actor_name: '演示教师', actor_role: 'teacher', action: 'knowledge_point.create', object_type: 'knowledge_point', object_id: 'kp-ineq', result: 'success', detail: '新增知识点「一元一次不等式」', created_at: daysAgo(18, 9, 30) },
  { id: 2, actor_id: 'u-admin', actor_name: '演示管理员', actor_role: 'admin', action: 'seed.run', object_type: 'system', object_id: null, result: 'success', detail: '幂等种子执行完成，行数无变化', created_at: daysAgo(20, 8, 0) },
  { id: 1, actor_id: null, actor_name: '系统', actor_role: 'system', action: 'system.start', object_type: 'system', object_id: null, result: 'success', detail: '服务启动，健康检查通过', created_at: daysAgo(20, 7, 59) },
]

export const systemParams: SystemParams = {
  thresholds: { mastered: 0.8, basic: 0.6, unstable: 0.4 },
  bkt: { p_init: 0.3, p_learn: 0.2, p_guess: 0.2, p_slip: 0.1, p_forget: 0 },
  llm_provider: 'template',
  rate_limit_per_minute: 120,
}

let counter = 1000

export function nextId(prefix: string): string {
  counter += 1
  return `${prefix}-${counter}`
}

export function publicUser(user: MockUser): User {
  return {
    id: user.id,
    username: user.username,
    display_name: user.display_name,
    roles: user.roles,
    is_active: user.is_active,
    created_at: user.created_at,
  }
}

export function userById(id: string): MockUser | undefined {
  return users.find((user) => user.id === id)
}

export function questionById(id: string): Question | undefined {
  return questions.find((question) => question.id === id)
}

export function courseById(id: string): Course | undefined {
  return courses.find((course) => course.id === id)
}

/* ------------------------------ 运行期可变状态 ------------------------------ */

/** 前驱边：knowledge_id 依赖 prerequisite_id（与需求池 kp_prerequisites 表同义） */
export const prerequisites: { knowledge_id: string; prerequisite_id: string }[] = [
  { knowledge_id: 'kp-linear', prerequisite_id: 'kp-alg' },
  { knowledge_id: 'kp-quad', prerequisite_id: 'kp-linear' },
  { knowledge_id: 'kp-ineq', prerequisite_id: 'kp-alg' },
  { knowledge_id: 'kp-linear-func', prerequisite_id: 'kp-func' },
  { knowledge_id: 'kp-quad-func', prerequisite_id: 'kp-func' },
  { knowledge_id: 'kp-func-concept', prerequisite_id: 'kp-set' },
  { knowledge_id: 'kp-monotone', prerequisite_id: 'kp-func-concept' },
]

/** 作答结果缓存：attempt_id → 结果，支持结果页刷新后仍能取到 */
export const attemptResults: Record<string, AttemptResult> = {}

/** 幂等键 → attempt_id。同一 key 重复提交直接回放首次结果 */
export const idempotency: Record<string, string> = {}

/** 课程级 BKT 参数（REQ-M4-009） */
export const tracingConfigs: Record<string, TracingConfig> = {
  'c-math': {
    course_id: 'c-math',
    course_name: '初中数学演示课',
    p_init: 0.3,
    p_learn: 0.2,
    p_guess: 0.2,
    p_slip: 0.1,
    p_forget: 0,
  },
  'c-func': {
    course_id: 'c-func',
    course_name: '高中函数专题',
    p_init: 0.25,
    p_learn: 0.22,
    p_guess: 0.18,
    p_slip: 0.08,
    p_forget: 0,
  },
}

export function appendAudit(log: Omit<AuditLog, 'id'>): void {
  const nextIdValue = auditLogs.reduce((max, row) => Math.max(max, row.id), 0) + 1
  auditLogs.unshift({ ...log, id: nextIdValue })
}
