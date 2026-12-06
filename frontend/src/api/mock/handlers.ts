/**
 * Mock 路由表：把需求池里的 REST 契约在浏览器内存里实现一遍。
 *
 * 设计原则：
 * - 路径、字段名与 requirements/需求池.md 完全一致，删除本文件后前端只需切
 *   VITE_USE_MOCK=false 即可对接真实后端；
 * - 判分、BKT 更新、错题生成、组卷无解这些"有业务含义"的行为都真实实现，
 *   不是返回一堆死数据，这样界面上的交互才经得起演示；
 * - 权限用 MockError(403) 显式表达，便于验证 403 页面与路由守卫。
 */

import { clamp01, classifyMastery } from '@/utils/format'
import { mulberry32, seedFrom, updateMastery } from '@/utils/bkt'
import { optionLine } from '@/utils/option'
import type {
  AttemptResult,
  AuditLog,
  CauseCode,
  ClassMember,
  Course,
  ErrorStats,
  GradeSummary,
  InviteCode,
  KnowledgeNode,
  LearningCurve,
  M2ErrorCode,
  MasteryTable,
  Page,
  PaperDetail,
  Question,
  QuestionOption,
  QuestionType,
  RecommendItem,
  ReplayResult,
  Role,
  SystemParams,
  TestPaper,
  TracingConfig,
  TracingPoint,
  WrongQuestion,
} from '../types'
import * as db from './db'

export class MockError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'MockError'
    this.status = status
  }
}

/**
 * M2 新路由专用：按后端统一错误包络返回
 * `{"error":{"code","message","details"}}`，旧接口仍用 `{detail}`。
 */
export class MockM2Error extends MockError {
  readonly code: M2ErrorCode

  readonly details: Record<string, unknown>

  constructor(
    status: number,
    code: M2ErrorCode,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(status, message)
    this.name = 'MockM2Error'
    this.code = code
    this.details = details
  }
}

interface Ctx {
  params: Record<string, string>
  query: Record<string, string>
  body: Record<string, unknown>
  currentUser: db.MockUser | null
}

type Handler = (ctx: Ctx) => unknown

interface Route {
  method: string
  regex: RegExp
  handler: Handler
  auth: boolean
  /** 成功状态码：前驱写入为 201，其余沿用 200 */
  status: number
  /** 是否使用 M2 统一错误包络（仅新路由） */
  m2: boolean
}

const routes: Route[] = []

function route(
  method: string,
  path: string,
  handler: Handler,
  auth = true,
  successStatus = 200,
  m2Envelope = false,
): void {
  const pattern = path.replace(/:([A-Za-z_]+)/g, '(?<$1>[^/]+)')
  routes.push({
    method,
    regex: new RegExp(`^${pattern}$`),
    handler,
    auth,
    status: successStatus,
    m2: m2Envelope,
  })
}

/* ------------------------------ 通用工具 ------------------------------ */

function num(value: unknown, fallback: number): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

function paginate<T>(items: T[], query: Record<string, string>, defaultSize = 10): Page<T> {
  const page = Math.max(1, num(query.page, 1))
  const size = Math.max(1, num(query.page_size ?? query.size, defaultSize))
  const start = (page - 1) * size
  return { items: items.slice(start, start + size), total: items.length, page, page_size: size }
}

function requireUser(ctx: Ctx): db.MockUser {
  if (!ctx.currentUser) throw new MockError(401, '未登录或令牌已失效')
  return ctx.currentUser
}

function requireRole(ctx: Ctx, ...roles: Role[]): db.MockUser {
  const user = requireUser(ctx)
  if (!roles.some((role) => user.roles.includes(role))) {
    throw new MockError(403, `需要 ${roles.join('/')} 角色，当前角色为 ${user.roles.join('/')}`)
  }
  return user
}

function classesOf(userId: string): { id: string; name: string; course_id: string; course_name: string }[] {
  return db.classMembers
    .filter((member) => member.user_id === userId)
    .map((member) => db.classes.find((cls) => cls.id === member.class_id))
    .filter((cls): cls is (typeof db.classes)[number] => Boolean(cls))
    .map((cls) => ({ id: cls.id, name: cls.name, course_id: cls.course_id, course_name: cls.course_name }))
}

function sessionUser(user: db.MockUser) {
  return { ...db.publicUser(user), classes: classesOf(user.id) }
}

function tokenOf(userId: string): string {
  return `mock.${userId}.${Date.now()}`
}

function resolveUser(authorization: string | undefined): db.MockUser | null {
  if (!authorization) return null
  const raw = authorization.replace(/^Bearer\s+/i, '')
  const [, userId] = raw.split('.')
  return db.userById(userId ?? '') ?? null
}

function masteryOf(userId: string, knowledgeId: string): number | null {
  const row = db.mastery[userId]
  if (!row) return null
  const value = row[knowledgeId]
  return value === undefined ? null : value
}

function setMastery(userId: string, knowledgeId: string, value: number): void {
  db.mastery[userId] = db.mastery[userId] ?? {}
  db.mastery[userId][knowledgeId] = clamp01(value)
}

/** 选中知识点时按 parent_id 展开整棵子树（BR-08），不沿前驱边 */
function knowledgeSubtreeIds(rootId: string): string[] {
  const ids = [rootId]
  const frontier = [rootId]
  while (frontier.length) {
    const current = frontier.shift() as string
    db.knowledgePoints
      .filter((kp) => kp.parent_id === current)
      .forEach((kp) => {
        ids.push(kp.id)
        frontier.push(kp.id)
      })
  }
  return ids
}

function shuffleWithRng<T>(items: T[], rnd: () => number): T[] {
  const copy = [...items]
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(rnd() * (i + 1))
    const temp = copy[i]
    copy[i] = copy[j]
    copy[j] = temp
  }
  return copy
}

function kpName(id: string): string {
  return db.knowledgePoints.find((kp) => kp.id === id)?.name ?? id
}

function courseItem(course: db.MockCourse): Course {
  return {
    id: course.id,
    code: course.code,
    name: course.name,
    semester: course.semester,
    owner_id: course.owner_id,
    owner_name: course.owner_name,
  }
}

function courseDetail(course: db.MockCourse) {
  return {
    ...courseItem(course),
    knowledge_point_count: db.knowledgePoints.filter((kp) => kp.course_id === course.id).length,
    question_count: db.questions.filter((question) => question.course_id === course.id).length,
    class_count: db.classes.filter((cls) => cls.course_id === course.id).length,
    created_at: course.created_at,
    updated_at: course.created_at,
  }
}

/** 当前用户在 Mock 中的可见课程；null 表示管理员不限制 */
function visibleCourseIds(user: db.MockUser): Set<string> | null {
  if (user.roles.includes('admin')) return null
  const ids = new Set<string>()
  if (user.roles.includes('teacher')) {
    db.courses.filter((course) => course.owner_id === user.id).forEach((course) => ids.add(course.id))
    db.classes
      .filter((cls) => cls.teacher_id === user.id)
      .forEach((cls) => ids.add(cls.course_id))
  }
  if (user.roles.includes('student')) {
    const classIds = db.classMembers
      .filter((member) => member.user_id === user.id)
      .map((member) => member.class_id)
    db.classes.filter((cls) => classIds.includes(cls.id)).forEach((cls) => ids.add(cls.course_id))
  }
  return ids
}

function readableCourse(ctx: Ctx, id: string): db.MockCourse {
  const user = requireUser(ctx)
  const course = db.courseById(id)
  const scope = visibleCourseIds(user)
  if (!course || (scope && !scope.has(course.id))) {
    throw new MockM2Error(403, 'forbidden', 'course not found or access denied')
  }
  return course
}

function manageableCourse(ctx: Ctx, id: string): db.MockCourse {
  const user = requireRole(ctx, 'teacher', 'admin')
  const course = db.courseById(id)
  if (!course || (!user.roles.includes('admin') && course.owner_id !== user.id)) {
    throw new MockM2Error(403, 'forbidden', 'course not found or access denied')
  }
  return course
}

function writableKnowledgePoint(ctx: Ctx, knowledgePointId: string): (typeof db.knowledgePoints)[number] {
  const user = requireRole(ctx, 'teacher', 'admin')
  const node = db.knowledgePoints.find((kp) => kp.id === knowledgePointId)
  const course = node?.course_id ? db.courseById(node.course_id) : undefined
  const isOwner = Boolean(course && course.owner_id === user.id)
  const isTeacher = Boolean(
    course && db.classes.some((cls) => cls.course_id === course.id && cls.teacher_id === user.id),
  )
  if (!node || !course || (!isOwner && !isTeacher && !user.roles.includes('admin'))) {
    throw new MockM2Error(403, 'forbidden', 'knowledge point not found or access denied')
  }
  return node
}

function nodeItem(node: (typeof db.knowledgePoints)[number]) {
  return {
    id: node.id,
    code: node.code,
    name: node.name,
    parent_id: node.parent_id,
    sort_order: node.sort_order,
    description: node.description,
    mastery: null,
  }
}

function courseReferences(courseId: string): { code: string; count: number }[] {
  const references: { code: string; count: number }[] = []
  const classes = db.classes.filter((cls) => cls.course_id === courseId).length
  if (classes) references.push({ code: 'classes', count: classes })
  const knowledgePoints = db.knowledgePoints.filter((kp) => kp.course_id === courseId).length
  if (knowledgePoints) references.push({ code: 'knowledge_points', count: knowledgePoints })
  const questions = db.questions.filter((question) => question.course_id === courseId)
  if (questions.length) references.push({ code: 'questions', count: questions.length })
  const questionIds = questions.map((question) => question.id)
  const tests = db.tests.filter((test) =>
    test.question_ids.some((questionId) => questionIds.includes(questionId)),
  ).length
  if (tests) references.push({ code: 'tests', count: tests })
  return references
}

function knowledgePointReferences(knowledgePointId: string): { code: string; count: number }[] {
  const references: { code: string; count: number }[] = []
  const children = db.knowledgePoints.filter((kp) => kp.parent_id === knowledgePointId).length
  if (children) references.push({ code: 'children', count: children })
  const questionIds = db.questions
    .filter((question) => question.knowledge_point_id === knowledgePointId)
    .map((question) => question.id)
  if (questionIds.length) references.push({ code: 'questions', count: questionIds.length })
  const testIds = db.tests
    .filter((test) => test.question_ids.some((questionId) => questionIds.includes(questionId)))
    .map((test) => test.id)
  const attempts = db.attempts.filter((attempt) => testIds.includes(attempt.test_id)).length
  if (attempts) references.push({ code: 'attempts', count: attempts })
  const testQuestions = db.tests.reduce(
    (total, test) => total + test.question_ids.filter((id) => questionIds.includes(id)).length,
    0,
  )
  if (testQuestions) references.push({ code: 'test_questions', count: testQuestions })
  const masterySnapshots = Object.values(db.mastery).filter(
    (row) => row[knowledgePointId] !== null && row[knowledgePointId] !== undefined,
  ).length
  if (masterySnapshots) references.push({ code: 'mastery_snapshots', count: masterySnapshots })
  return references
}

function paperView(test: (typeof db.tests)[number]): TestPaper {
  return {
    id: test.id,
    course_id: test.course_id,
    title: test.title,
    status: test.status,
    question_count: test.question_ids.length,
    total_score: test.question_ids.length * test.score,
    created_at: test.created_at,
  }
}

function paperDetail(test: (typeof db.tests)[number]): PaperDetail {
  return {
    ...paperView(test),
    questions: test.question_ids
      .map((id) => db.questionById(id))
      .filter((question): question is Question => Boolean(question))
      .map((question) => ({ question, score: test.score })),
  }
}

function normalizeAnswer(value: unknown): string[] {
  if (Array.isArray(value)) return value.map((item) => String(item))
  if (value === null || value === undefined || value === '') return []
  return [String(value)]
}

function judge(question: Question, answer: string[]): boolean {
  if (question.question_type === 'multiple_choice') {
    const expected = normalizeAnswer(question.correct_answer.keys).sort()
    const actual = [...new Set(answer)].sort()
    return actual.length === expected.length && actual.every((item, index) => item === expected[index])
  }
  if (question.question_type === 'true_false') {
    const expected = question.correct_answer.value === true ? 'true' : 'false'
    return answer.length === 1 && answer[0].toLowerCase() === expected
  }
  if (question.question_type === 'fill_blank') {
    const expected = String(question.correct_answer.text ?? '').trim().toLowerCase().replace(/\s+/g, '')
    return answer.length === 1 && answer[0].trim().toLowerCase().replace(/\s+/g, '') === expected
  }
  return answer.includes(String(question.correct_answer.key ?? ''))
}

function buildTree(courseId: string): KnowledgeNode[] {
  const nodes: KnowledgeNode[] = db.knowledgePoints
    .filter((kp) => kp.course_id === courseId)
    .map((kp) => ({ ...nodeItem(kp), children: [] }))
  const index = new Map(nodes.map((node) => [node.id, node]))
  const roots: KnowledgeNode[] = []
  for (const node of nodes) {
    const parent = node.parent_id ? index.get(node.parent_id) : undefined
    if (parent) parent.children.push(node)
    else roots.push(node)
  }
  const sortRecursive = (list: KnowledgeNode[]): void => {
    list.sort(
      (a, b) => a.sort_order - b.sort_order || a.code.localeCompare(b.code) || a.id.localeCompare(b.id),
    )
    list.forEach((node) => sortRecursive(node.children))
  }
  sortRecursive(roots)
  return roots
}

function closureOf(knowledgeId: string): string[] {
  const result: string[] = []
  const queue = [knowledgeId]
  while (queue.length) {
    const current = queue.shift() as string
    for (const edge of db.prerequisites.filter((row) => row.knowledge_id === current)) {
      if (!result.includes(edge.prerequisite_id)) {
        result.push(edge.prerequisite_id)
        queue.push(edge.prerequisite_id)
      }
    }
  }
  return result
}

/**
 * 沿现有前驱边找 `from -> ... -> to` 的简单路径（含首尾）。
 * 新增边 `to` 依赖 `from` 后成环，环路径为 `to -> from -> ... -> to`。
 */
function prerequisitePath(from: string, to: string): string[] | null {
  const queue: string[][] = [[from]]
  const visited = new Set([from])
  while (queue.length) {
    const path = queue.shift() as string[]
    const current = path[path.length - 1]
    if (current === to) return path
    const nextIds = db.prerequisites
      .filter((edge) => edge.knowledge_id === current)
      .map((edge) => edge.prerequisite_id)
      .sort()
    for (const nextId of nextIds) {
      if (visited.has(nextId)) continue
      visited.add(nextId)
      queue.push([...path, nextId])
    }
  }
  return null
}

function answeredQuestionIds(userId: string): Set<string> {
  const ids = new Set<string>()
  Object.values(db.attemptResults)
    .filter((result) => db.attempts.find((row) => row.id === result.attempt_id)?.user_id === userId)
    .forEach((result) => result.items.forEach((item) => ids.add(item.question_id)))
  db.wrongQuestions.filter((row) => row.user_id === userId).forEach((row) => ids.add(row.question_id))
  return ids
}

function buildRecommendations(userId: string, limit: number): RecommendItem[] {
  const answered = answeredQuestionIds(userId)
  const weak = Object.entries(db.mastery[userId] ?? {})
    .filter((entry): entry is [string, number] => entry[1] !== null && entry[1] < 0.6)
    .sort((a, b) => a[1] - b[1])
  const result: RecommendItem[] = []
  for (const [knowledgeId, mastery] of weak) {
    const subtree = knowledgeSubtreeIds(knowledgeId)
    const candidates = db.questions.filter(
      (question) =>
        subtree.includes(question.knowledge_point_id) &&
        question.status === 'published' &&
        !answered.has(question.id),
    )
    const picked = candidates.sort((a, b) => a.difficulty - b.difficulty)[0]
    if (!picked) continue
    const gap = closureOf(knowledgeId).find((id) => (masteryOf(userId, id) ?? 0) < 0.6)
    const reasonCode: CauseCode = gap ? 'prerequisite_gap' : mastery < 0.4 ? 'unmastered' : 'slip'
    const reason = gap
      ? `这道题本身不难，卡点在它的前置知识点【${kpName(gap)}】——那里掌握度只有 ${Math.round((masteryOf(userId, gap) ?? 0) * 100)}%。先补前置，本题正确率会显著上升。`
      : `你在【${kpName(knowledgeId)}】上掌握度为 ${Math.round(mastery * 100)}%，且尚未做过这道题，建议先用它巩固，再回到综合题。`
    result.push({
      question: picked,
      knowledge_id: knowledgeId,
      knowledge_name: kpName(knowledgeId),
      mastery,
      difficulty: picked.difficulty,
      reason_code: reasonCode,
      reason,
      provider: 'template',
      score: Number((1 - mastery).toFixed(4)),
    })
    if (result.length >= limit) break
  }
  return result
}

function isoDate(iso: string): string {
  return iso.slice(0, 10)
}

function curveFor(userId: string, knowledgeId: string, days: number): TracingPoint[] {
  const final = masteryOf(userId, knowledgeId) ?? 0.3
  const rnd = mulberry32(seedFrom(`${userId}:${knowledgeId}`))
  const points: TracingPoint[] = []
  const steps = 10
  for (let step = steps; step >= 0; step -= 1) {
    const progress = 1 - step / steps
    const noise = (rnd() - 0.5) * 0.06
    const value = clamp01(final * (0.5 + 0.5 * progress) + noise)
    const offsetDays = Math.round((step / steps) * days)
    points.push({
      date: isoDate(db.daysAgo(offsetDays)),
      mastery: Number(value.toFixed(3)),
    })
  }
  return points
}

/* ------------------------------ 认证 ------------------------------ */

route('POST', '/auth/login', ({ body }) => {
  const username = String(body.username ?? '').trim()
  const password = String(body.password ?? '')
  const user = db.users.find((row) => row.username === username)
  if (!user || user.password !== password) {
    throw new MockError(401, '用户名或密码错误')
  }
  if (!user.is_active) {
    throw new MockError(403, '账号已停用，请联系管理员')
  }
  db.appendAudit({
    actor_id: user.id,
    actor_name: user.display_name,
    actor_role: user.roles[0] ?? 'student',
    action: 'auth.login',
    object_type: 'user',
    object_id: user.id,
    result: 'success',
    detail: '登录成功',
    created_at: new Date().toISOString(),
  })
  return {
    access_token: tokenOf(user.id),
    refresh_token: tokenOf(user.id),
    token_type: 'bearer',
  }
}, false)

route('POST', '/auth/register', ({ body }) => {
  const username = String(body.username ?? '').trim()
  const password = String(body.password ?? '')
  const displayName = String(body.display_name ?? '').trim()
  if (username.length < 3) throw new MockError(422, '用户名至少 3 个字符')
  if (password.length < 8) throw new MockError(422, '口令至少 8 个字符')
  if (!displayName) throw new MockError(422, '显示名称不能为空')
  if (db.users.some((row) => row.username === username)) {
    throw new MockError(409, '用户名已被占用')
  }
  const user: db.MockUser = {
    id: db.nextId('u'),
    username,
    password,
    display_name: displayName,
    roles: ['student'],
    is_active: true,
    created_at: new Date().toISOString(),
  }
  db.users.push(user)
  // 与后端一致：注册返回 UserOut，不签发令牌（C-01）
  return sessionUser(user)
}, false)

route('POST', '/auth/refresh', ({ body }) => {
  const refresh = String(body.refresh_token ?? '')
  const user = resolveUser(`Bearer ${refresh}`)
  if (!user) throw new MockError(401, 'refresh 令牌无效')
  return {
    access_token: tokenOf(user.id),
    refresh_token: tokenOf(user.id),
    token_type: 'bearer',
  }
}, false)

route('POST', '/auth/logout', () => ({ ok: true }), false)

route('GET', '/users/me', (ctx) => sessionUser(requireUser(ctx)))

/* ------------------------------ 用户与角色 ------------------------------ */

route('GET', '/users', (ctx) => {
  requireRole(ctx, 'admin')
  const keyword = (ctx.query.keyword ?? '').trim()
  const role = ctx.query.role
  const rows = db.users
    .filter((user) => (keyword ? user.username.includes(keyword) || user.display_name.includes(keyword) : true))
    .filter((user) => (role ? user.roles.includes(role as Role) : true))
    .map((user) => ({
      ...db.publicUser(user),
      classes: classesOf(user.id).map((cls) => cls.name),
    }))
  return paginate(rows, ctx.query)
})

route('PUT', '/users/:id/role', (ctx) => {
  requireRole(ctx, 'admin')
  const user = db.users.find((row) => row.id === ctx.params.id)
  if (!user) throw new MockError(404, '用户不存在')
  const role = String(ctx.body.role ?? '') as Role
  if (!['student', 'teacher', 'admin'].includes(role)) throw new MockError(422, '角色只能是 student/teacher/admin')
  const before = user.roles.join('/')
  user.roles = [role]
  db.appendAudit({
    actor_id: ctx.currentUser?.id ?? null,
    actor_name: ctx.currentUser?.display_name ?? '系统',
    actor_role: 'admin',
    action: 'user.role.update',
    object_type: 'user',
    object_id: user.id,
    result: 'success',
    detail: `角色 ${before} → ${role}`,
    created_at: new Date().toISOString(),
  })
  return db.publicUser(user)
})

/* ------------------------------ 班级与邀请码 ------------------------------ */

route('GET', '/classes', (ctx) => {
  requireUser(ctx)
  const courseId = ctx.query.course_id
  return db.classes
    .filter((cls) => (courseId ? cls.course_id === courseId : true))
    .map((cls) => ({ ...cls, member_count: db.classMembers.filter((m) => m.class_id === cls.id).length }))
})

route('POST', '/classes', (ctx) => {
  const user = requireRole(ctx, 'teacher', 'admin')
  const course = db.courseById(String(ctx.body.course_id ?? ''))
  if (!course) throw new MockError(404, '课程不存在')
  const name = String(ctx.body.name ?? '').trim()
  if (!name) throw new MockError(422, '班级名称不能为空')
  const cls = {
    id: db.nextId('cls'),
    course_id: course.id,
    course_name: course.name,
    teacher_id: user.id,
    teacher_name: user.display_name,
    name,
    member_count: 0,
    created_at: new Date().toISOString(),
  }
  db.classes.push(cls)
  db.inviteCodes.push({
    code: Math.random().toString(36).slice(2, 8).toUpperCase(),
    class_id: cls.id,
    class_name: cls.name,
    expires_at: db.daysAgo(-30, 23, 59),
    is_active: true,
  })
  return cls
})

route('POST', '/classes/join', (ctx) => {
  const user = requireUser(ctx)
  const code = String(ctx.body.code ?? '').trim().toUpperCase()
  const invite = db.inviteCodes.find((row) => row.code === code && row.is_active)
  if (!invite) throw new MockError(404, '邀请码无效或已撤销')
  if (new Date(invite.expires_at).getTime() < Date.now()) throw new MockError(410, '邀请码已过期，请向教师索取新码')
  if (db.classMembers.some((row) => row.class_id === invite.class_id && row.user_id === user.id)) {
    throw new MockError(409, '你已在该班级中，无需重复加入')
  }
  db.classMembers.push({ class_id: invite.class_id, user_id: user.id, joined_at: new Date().toISOString() })
  return db.classes.find((cls) => cls.id === invite.class_id) ?? null
})

route('GET', '/classes/:id/members', (ctx) => {
  requireUser(ctx)
  const members: ClassMember[] = db.classMembers
    .filter((row) => row.class_id === ctx.params.id)
    .map((row) => {
      const user = db.userById(row.user_id)
      const values = Object.values(db.mastery[row.user_id] ?? {}).filter(
        (value): value is number => value !== null,
      )
      return {
        user_id: row.user_id,
        username: user?.username ?? row.user_id,
        display_name: user?.display_name ?? row.user_id,
        joined_at: row.joined_at,
        avg_mastery: values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null,
      }
    })
  return members
})

route('DELETE', '/classes/:id/members/:uid', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const index = db.classMembers.findIndex(
    (row) => row.class_id === ctx.params.id && row.user_id === ctx.params.uid,
  )
  if (index < 0) throw new MockError(404, '该学生不在班级中')
  db.classMembers.splice(index, 1)
  return { ok: true }
})

route('GET', '/classes/:id/invite-codes', (ctx) => {
  requireUser(ctx)
  return db.inviteCodes.filter((row) => row.class_id === ctx.params.id)
})

route('POST', '/classes/:id/invite-codes', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const cls = db.classes.find((row) => row.id === ctx.params.id)
  if (!cls) throw new MockError(404, '班级不存在')
  const code: InviteCode = {
    code: Math.random().toString(36).slice(2, 8).toUpperCase(),
    class_id: cls.id,
    class_name: cls.name,
    expires_at: db.daysAgo(-30, 23, 59),
    is_active: true,
  }
  db.inviteCodes.push(code)
  return code
})

route('DELETE', '/invite-codes/:code', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const invite = db.inviteCodes.find((row) => row.code === ctx.params.code)
  if (!invite) throw new MockError(404, '邀请码不存在')
  invite.is_active = false
  return { ok: true }
})

/* ------------------------------ 课程 ------------------------------ */

route(
  'GET',
  '/courses',
  (ctx) => {
    const user = requireUser(ctx)
    const keyword = (ctx.query.q ?? '').trim().toLowerCase()
    const semester = (ctx.query.semester ?? '').trim()
    const scope = visibleCourseIds(user)
    let rows = db.courses.filter((course) => !scope || scope.has(course.id))
    if (semester) rows = rows.filter((course) => course.semester === semester)
    if (keyword) {
      rows = rows.filter(
        (course) =>
          course.name.toLowerCase().includes(keyword) || course.code.toLowerCase().includes(keyword),
      )
    }
    rows = [...rows].sort((a, b) => a.code.localeCompare(b.code) || a.id.localeCompare(b.id))
    const page = Math.max(1, num(ctx.query.page, 1))
    const size = Math.min(100, Math.max(1, num(ctx.query.page_size, 20)))
    const start = (page - 1) * size
    return {
      items: rows.slice(start, start + size).map(courseItem),
      total: rows.length,
      page,
      page_size: size,
    }
  },
  true,
  200,
  true,
)

route(
  'POST',
  '/courses',
  (ctx) => {
    const user = requireRole(ctx, 'teacher', 'admin')
    const code = String(ctx.body.code ?? '').trim()
    const name = String(ctx.body.name ?? '').trim()
    const semester = String(ctx.body.semester ?? '').trim()
    if (!code || !name || !semester) {
      throw new MockM2Error(422, 'invalid_format', 'code, name and semester are required')
    }
    if (db.courses.some((course) => course.code === code)) {
      throw new MockM2Error(409, 'course_code_exists', 'course code already exists', {
        course_code: code,
      })
    }
    const course: db.MockCourse = {
      id: db.nextId('c'),
      code,
      name,
      semester,
      owner_id: user.id,
      owner_name: user.display_name,
      created_at: new Date().toISOString(),
    }
    db.courses.push(course)
    return courseItem(course)
  },
  true,
  201,
  true,
)

route(
  'GET',
  '/courses/:id',
  (ctx) => courseDetail(readableCourse(ctx, ctx.params.id)),
  true,
  200,
  true,
)

route(
  'PUT',
  '/courses/:id',
  (ctx) => {
    const course = manageableCourse(ctx, ctx.params.id)
    if (ctx.body.name !== undefined) course.name = String(ctx.body.name).trim()
    if (ctx.body.semester !== undefined) course.semester = String(ctx.body.semester).trim()
    return courseItem(course)
  },
  true,
  200,
  true,
)

route(
  'DELETE',
  '/courses/:id',
  (ctx) => {
    const course = manageableCourse(ctx, ctx.params.id)
    const references = courseReferences(course.id)
    if (references.length) {
      throw new MockM2Error(409, 'course_has_references', 'course has references', { references })
    }
    db.courses.splice(db.courses.indexOf(course), 1)
  },
  true,
  204,
  true,
)

/* ------------------------------ 知识点 ------------------------------ */

route(
  'GET',
  '/courses/:courseId/knowledge-points',
  (ctx) => {
    const course = readableCourse(ctx, ctx.params.courseId)
    return { course_id: course.id, nodes: buildTree(course.id) }
  },
  true,
  200,
  true,
)

route(
  'GET',
  '/knowledge-points/search',
  (ctx) => {
    const courseId = String(ctx.query.course_id ?? '')
    if (!courseId) throw new MockM2Error(422, 'invalid_format', 'course_id is required')
    const course = readableCourse(ctx, courseId)
    const keyword = (ctx.query.q ?? '').trim().toLowerCase()
    const limit = Math.min(50, Math.max(1, num(ctx.query.limit, 20)))
    const items = db.knowledgePoints
      .filter((kp) => kp.course_id === course.id)
      .filter(
        (kp) =>
          !keyword ||
          kp.name.toLowerCase().includes(keyword) ||
          kp.code.toLowerCase().includes(keyword),
      )
      .sort(
        (a, b) =>
          a.sort_order - b.sort_order || a.code.localeCompare(b.code) || a.id.localeCompare(b.id),
      )
      .slice(0, limit)
      .map(nodeItem)
    return { items, total: items.length }
  },
  true,
  200,
  true,
)

route(
  'GET',
  '/knowledge-points/:id/prerequisites',
  (ctx) => {
    const node = db.knowledgePoints.find((kp) => kp.id === ctx.params.id)
    if (!node?.course_id) {
      throw new MockM2Error(403, 'forbidden', 'knowledge point not found or access denied')
    }
    readableCourse(ctx, node.course_id)
    const items = db.prerequisites
      .filter((edge) => edge.knowledge_id === node.id)
      .map((edge) => db.knowledgePoints.find((kp) => kp.id === edge.prerequisite_id))
      .filter((kp): kp is (typeof db.knowledgePoints)[number] => Boolean(kp))
      .sort((a, b) => a.code.localeCompare(b.code) || a.id.localeCompare(b.id))
      .map((kp) => ({ id: kp.id, code: kp.code, name: kp.name }))
    return { knowledge_point_id: node.id, items }
  },
  true,
  200,
  true,
)

route(
  'POST',
  '/knowledge-points',
  (ctx) => {
    const user = requireRole(ctx, 'teacher', 'admin')
    const course = db.courseById(String(ctx.body.course_id ?? ''))
    if (!course) throw new MockM2Error(403, 'forbidden', 'course not found or access denied')
    const isOwner = course.owner_id === user.id
    const isTeacher = db.classes.some(
      (cls) => cls.course_id === course.id && cls.teacher_id === user.id,
    )
    if (!isOwner && !isTeacher && !user.roles.includes('admin')) {
      throw new MockM2Error(403, 'forbidden', 'course not found or access denied')
    }
    const code = String(ctx.body.code ?? '').trim()
    const name = String(ctx.body.name ?? '').trim()
    if (!code || !name) {
      throw new MockM2Error(422, 'invalid_format', 'code and name are required')
    }
    const parentId = ctx.body.parent_id ? String(ctx.body.parent_id) : null
    if (
      parentId &&
      !db.knowledgePoints.some((kp) => kp.id === parentId && kp.course_id === course.id)
    ) {
      throw new MockM2Error(422, 'invalid_parent', 'parent knowledge point not found in this course', {
        parent_id: parentId,
      })
    }
    if (db.knowledgePoints.some((kp) => kp.course_id === course.id && kp.code === code)) {
      throw new MockM2Error(
        409,
        'kp_code_exists',
        'knowledge point code already exists in this course',
        { kp_code: code },
      )
    }
    const node = {
      id: db.nextId('kp'),
      course_id: course.id,
      parent_id: parentId,
      code,
      name,
      description: String(ctx.body.description ?? ''),
      sort_order: num(ctx.body.sort_order, 0),
      mastery: null,
    }
    db.knowledgePoints.push(node)
    return nodeItem(node)
  },
  true,
  201,
  true,
)

route(
  'PUT',
  '/knowledge-points/:id',
  (ctx) => {
    const node = writableKnowledgePoint(ctx, ctx.params.id)
    if ('parent_id' in ctx.body) {
      const parentId = ctx.body.parent_id ? String(ctx.body.parent_id) : null
      if (parentId !== node.parent_id) {
        if (parentId) {
          const parent = db.knowledgePoints.find((kp) => kp.id === parentId)
          if (!parent || parent.course_id !== node.course_id) {
            throw new MockM2Error(
              422,
              'invalid_parent',
              'parent knowledge point not found in this course',
              { parent_id: parentId },
            )
          }
          if (knowledgeSubtreeIds(node.id).includes(parentId)) {
            throw new MockM2Error(422, 'tree_cycle', 'parent change would create a cycle', {
              knowledge_point_id: node.id,
              parent_id: parentId,
            })
          }
        }
        node.parent_id = parentId
      }
    }
    if (ctx.body.name !== undefined) node.name = String(ctx.body.name).trim()
    if (ctx.body.description !== undefined) node.description = String(ctx.body.description)
    if (ctx.body.sort_order !== undefined) node.sort_order = num(ctx.body.sort_order, node.sort_order)
    return nodeItem(node)
  },
  true,
  200,
  true,
)

route(
  'DELETE',
  '/knowledge-points/:id',
  (ctx) => {
    const node = writableKnowledgePoint(ctx, ctx.params.id)
    const references = knowledgePointReferences(node.id)
    if (references.length) {
      throw new MockM2Error(409, 'kp_has_references', 'knowledge point has references', {
        references,
      })
    }
    for (let index = db.prerequisites.length - 1; index >= 0; index -= 1) {
      const edge = db.prerequisites[index]
      if (edge.knowledge_id === node.id || edge.prerequisite_id === node.id) {
        db.prerequisites.splice(index, 1)
      }
    }
    db.knowledgePoints.splice(db.knowledgePoints.indexOf(node), 1)
  },
  true,
  204,
  true,
)

route(
  'POST',
  '/courses/:courseId/knowledge-points/:id/prerequisites',
  (ctx) => {
    requireRole(ctx, 'teacher', 'admin')
    const courseId = String(ctx.params.courseId)
    const target = db.knowledgePoints.find((kp) => kp.id === ctx.params.id)
    const source = db.knowledgePoints.find((kp) => kp.id === String(ctx.body.prerequisite_id ?? ''))
    if (!target || !source) throw new MockM2Error(404, 'missing_node', '知识点不存在')
    if (target.course_id !== courseId || source.course_id !== courseId) {
      throw new MockM2Error(422, 'cross_course', '知识点不属于该课程')
    }
    if (db.prerequisites.some((edge) => edge.knowledge_id === target.id && edge.prerequisite_id === source.id)) {
      throw new MockM2Error(409, 'duplicate_relation', '该前驱关系已存在')
    }
    const path = prerequisitePath(source.id, target.id)
    if (path) {
      throw new MockM2Error(422, 'prerequisite_cycle', 'prerequisite relation creates a cycle', {
        cycle_path: [target.id, ...path],
      })
    }
    db.prerequisites.push({ knowledge_id: target.id, prerequisite_id: source.id })
    return { course_id: courseId, knowledge_point_id: target.id, prerequisite_id: source.id }
  },
  true,
  201,
  true,
)

/* ------------------------------ 题库（M3 契约） ------------------------------ */

function uiLine(option: QuestionOption): string {
  return optionLine(option)
}

function uiOptionsToApi(options: QuestionOption[] | null): { choices: string[] } | null {
  if (!options?.length) return null
  return { choices: options.map(uiLine) }
}

function apiOptionsToUi(options: unknown): QuestionOption[] | null {
  const choices = (options as { choices?: unknown } | null)?.choices
  if (!Array.isArray(choices) || !choices.length) return null
  return choices.map((line, index) => {
    const text = String(line)
    const matched = /^([A-Za-z])[.、)]\s*(.*)$/.exec(text)
    return matched
      ? { key: matched[1].toUpperCase(), text: matched[2], raw: text }
      : { key: String.fromCharCode(65 + index), text, raw: text }
  })
}

function apiAnswerToUi(
  type: QuestionType,
  answer: Record<string, unknown>,
  options: QuestionOption[] | null,
): Record<string, unknown> {
  const keyOf = (value: unknown): string => {
    const line = String(value ?? '')
    const matched = (options ?? []).find((option) => uiLine(option) === line || option.text === line)
    if (matched) return matched.key
    const letter = /^([A-Za-z])[.、)]/.exec(line)
    return letter ? letter[1].toUpperCase() : ''
  }
  if (type === 'single_choice') return { key: keyOf(answer.choice) }
  if (type === 'multiple_choice') {
    const values = Array.isArray(answer.choices) ? (answer.choices as unknown[]) : []
    return { keys: values.map(keyOf).filter(Boolean) }
  }
  if (type === 'true_false') return { value: answer.answer === true }
  return { text: String(answer.text ?? '') }
}

function uiAnswerToApi(
  type: QuestionType,
  answer: Record<string, unknown>,
  options: QuestionOption[] | null,
): Record<string, unknown> {
  const lineOf = (key: string): string => {
    const option = (options ?? []).find((item) => item.key === key)
    return option ? uiLine(option) : key
  }
  if (type === 'single_choice') return { choice: lineOf(String(answer.key ?? '')) }
  if (type === 'multiple_choice') {
    const keys = Array.isArray(answer.keys) ? (answer.keys as string[]) : []
    return { choices: keys.map(lineOf) }
  }
  if (type === 'true_false') return { answer: answer.value === true }
  return { text: String(answer.text ?? '') }
}

function toApiQuestion(question: Question): Record<string, unknown> {
  return {
    id: question.id,
    course_id: question.course_id,
    knowledge_point_id: question.knowledge_point_id,
    code: question.code,
    question_type: question.question_type,
    stem: question.stem,
    options: uiOptionsToApi(question.options),
    correct_answer: uiAnswerToApi(question.question_type, question.correct_answer, question.options),
    difficulty: question.difficulty,
    status: question.status,
    created_at: question.created_at,
  }
}

function normalizeApiQuestion(body: Record<string, unknown>): Omit<Question, 'id' | 'created_at'> {
  const questionType = String(body.question_type ?? '') as QuestionType
  if (!['single_choice', 'multiple_choice', 'true_false', 'fill_blank'].includes(questionType)) {
    throw new MockError(422, '题型只能是单选/多选/判断/填空')
  }
  const difficulty = num(body.difficulty, 0)
  if (difficulty < 1 || difficulty > 5) throw new MockError(422, '难度必须在 1–5 之间')
  const stem = String(body.stem ?? '').trim()
  if (!stem) throw new MockError(422, '题干不能为空')
  const options = apiOptionsToUi(body.options)
  const answer = (body.correct_answer ?? {}) as Record<string, unknown>

  if (questionType === 'single_choice') {
    const choice = String(answer.choice ?? '')
    if (!options?.length) throw new MockError(422, '单选题 choices 不能为空')
    if (!options.some((option) => uiLine(option) === choice || option.text === choice)) {
      throw new MockError(422, '单选题 correct_answer.choice 必须是 choices 之一')
    }
  }
  if (questionType === 'multiple_choice') {
    const choices = (answer.choices ?? []) as unknown[]
    if (!options?.length) throw new MockError(422, '多选题 choices 不能为空')
    if (!Array.isArray(choices) || !choices.length) {
      throw new MockError(422, '多选题 correct_answer.choices 不能为空')
    }
    if (choices.some((value) => !options.some((option) => uiLine(option) === String(value) || option.text === String(value)))) {
      throw new MockError(422, '多选题 correct_answer.choices 必须是 options.choices 的非空子集')
    }
  }
  if (questionType === 'true_false' && typeof answer.answer !== 'boolean') {
    throw new MockError(422, '判断题 correct_answer.answer 必须是布尔值')
  }
  if (questionType === 'fill_blank' && !String(answer.text ?? '').trim()) {
    throw new MockError(422, '填空题 correct_answer.text 不能为空')
  }

  const kp = db.knowledgePoints.find((row) => row.id === String(body.knowledge_point_id ?? ''))
  if (!kp) throw new MockError(422, '知识点不存在')
  if (!db.courseById(String(body.course_id ?? ''))) throw new MockError(404, '课程不存在')

  return {
    course_id: String(body.course_id ?? ''),
    knowledge_point_id: kp.id,
    knowledge_name: kp.name,
    code: String(body.code ?? '').trim().toUpperCase(),
    question_type: questionType,
    stem,
    options: questionType === 'fill_blank' || questionType === 'true_false' ? null : options,
    correct_answer: apiAnswerToUi(questionType, answer, options),
    difficulty,
    status: 'draft',
  }
}

route('GET', '/questions', (ctx) => {
  requireUser(ctx)
  const { knowledge_point_id: knowledgeId, difficulty, question_type: questionType, status, code, course_id: courseId } = ctx.query
  const rows = db.questions
    .filter((question) => (courseId ? question.course_id === courseId : true))
    .filter((question) => (knowledgeId ? question.knowledge_point_id === knowledgeId : true))
    .filter((question) => (difficulty ? question.difficulty === Number(difficulty) : true))
    .filter((question) => (questionType ? question.question_type === questionType : true))
    .filter((question) => (status ? question.status === status : true))
    .filter((question) => (code ? question.code === code.toUpperCase() : true))
  const page = paginate(rows, ctx.query, 20)
  return { ...page, items: page.items.map(toApiQuestion) }
})

route('POST', '/questions', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const payload = normalizeApiQuestion(ctx.body)
  if (!payload.code) throw new MockError(422, '题目编码不能为空')
  if (db.questions.some((question) => question.course_id === payload.course_id && question.code === payload.code)) {
    throw new MockError(409, `题目编码 ${payload.code} 已存在`)
  }
  const question: Question = { ...payload, id: db.nextId('q'), created_at: new Date().toISOString() }
  db.questions.push(question)
  return toApiQuestion(question)
})

route('PUT', '/questions/:id', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const index = db.questions.findIndex((question) => question.id === ctx.params.id)
  if (index < 0) throw new MockError(404, '题目不存在')
  const current = db.questions[index]
  const payload = normalizeApiQuestion({ ...current, ...ctx.body, course_id: current.course_id })
  db.questions[index] = { ...current, ...payload, status: current.status }
  return toApiQuestion(db.questions[index])
})

route('PATCH', '/questions/:id/status', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const question = db.questions.find((row) => row.id === ctx.params.id)
  if (!question) throw new MockError(404, '题目不存在')
  const status = String(ctx.body.status ?? '')
  if (status !== 'published' && status !== 'retired') throw new MockError(422, 'status 只能是 published/retired')
  question.status = status
  return toApiQuestion(question)
})

route('DELETE', '/questions/:id', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const question = db.questions.find((row) => row.id === ctx.params.id)
  if (!question) throw new MockError(404, '题目不存在')
  const usedBy = db.tests.filter((test) => test.question_ids.includes(question.id))
  if (usedBy.length) {
    throw new MockError(409, `题目已被试卷引用：${usedBy.map((test) => test.title).join('、')}，不可删除，可改为停用`)
  }
  question.status = 'retired'
  return null
})

route('GET', '/questions/stats', (ctx) => {
  requireUser(ctx)
  const knowledgeId = ctx.query.knowledge_point_id ?? ''
  const pool = db.questions.filter((question) => question.knowledge_point_id === knowledgeId)
  const stats = {
    knowledge_point_id: knowledgeId,
    knowledge_point_name: kpName(knowledgeId),
    by_difficulty: {} as Record<string, number>,
    by_type: {} as Record<string, number>,
  }
  pool.forEach((question) => {
    stats.by_difficulty[String(question.difficulty)] = (stats.by_difficulty[String(question.difficulty)] ?? 0) + 1
    stats.by_type[question.question_type] = (stats.by_type[question.question_type] ?? 0) + 1
  })
  return stats
})

function parseImportCsv(csv: string, courseId: string) {
  const columns = ['question_type', 'code', 'stem', 'knowledge_point_code', 'options', 'correct_answer', 'difficulty']
  const lines = csv.split(/\r?\n/).filter((line) => line.trim())
  const header = (lines[0] ?? '').split(',').map((cell) => cell.trim())
  if (!columns.every((column) => header.includes(column))) {
    throw new MockError(422, `CSV 列必须包含: ${columns.join(', ')}`)
  }
  const errors: { row: number; error: string }[] = []
  let created = 0
  lines.slice(1).forEach((line, index) => {
    const rowNo = index + 2
    const cells = line.split(',')
    const record: Record<string, string> = {}
    header.forEach((name, order) => {
      record[name] = (cells[order] ?? '').trim()
    })
    try {
      const kp = db.knowledgePoints.find(
        (row) => row.course_id === courseId && row.code === record.knowledge_point_code,
      )
      if (!kp) throw new MockError(422, `知识点编码无法映射：${record.knowledge_point_code}`)
      const type = record.question_type as QuestionType
      if (!['single_choice', 'multiple_choice', 'true_false', 'fill_blank'].includes(type)) {
        throw new MockError(422, `未知题型：${record.question_type}`)
      }
      const choices = record.options ? record.options.split('|').filter(Boolean) : []
      const apiQuestion = {
        course_id: courseId,
        knowledge_point_id: kp.id,
        code: record.code,
        question_type: type,
        stem: record.stem,
        difficulty: Number(record.difficulty),
        options: choices.length ? { choices } : null,
        correct_answer:
          type === 'single_choice'
            ? { choice: record.correct_answer }
            : type === 'multiple_choice'
              ? { choices: record.correct_answer.split('|').filter(Boolean) }
              : type === 'true_false'
                ? { answer: record.correct_answer === 'true' }
                : { text: record.correct_answer },
      }
      const payload = normalizeApiQuestion(apiQuestion)
      if (db.questions.some((question) => question.course_id === courseId && question.code === payload.code)) {
        throw new MockError(409, `题目编码重复：${payload.code}`)
      }
      db.questions.push({ ...payload, id: db.nextId('q'), created_at: new Date().toISOString() })
      created += 1
    } catch (error) {
      errors.push({ row: rowNo, error: error instanceof Error ? error.message : '未知错误' })
    }
  })
  return { total: Math.max(0, lines.length - 1), created, errors }
}

route('POST', '/questions/import', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const courseId = String(ctx.body.course_id ?? '')
  const csv = String(ctx.body.csv ?? '')
  if (!courseId) throw new MockError(422, '缺少 course_id')
  if (!csv.trim()) throw new MockError(422, 'CSV 内容为空')
  return parseImportCsv(csv, courseId)
})

/* ------------------------------ 组卷与试卷（M3 契约） ------------------------------ */

route('POST', '/tests/generate', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const knowledgeId = String(ctx.body.knowledge_point_id ?? '')
  const quotas = Array.isArray(ctx.body.difficulty_quotas)
    ? (ctx.body.difficulty_quotas as { difficulty: number; count: number }[])
    : []
  if (!db.knowledgePoints.some((kp) => kp.id === knowledgeId)) {
    throw new MockError(422, '知识点不存在')
  }
  if (!quotas.length) throw new MockError(422, 'difficulty_quotas 不能为空')

  const subtree = knowledgeSubtreeIds(knowledgeId)
  const seedInput = typeof ctx.body.seed === "number" ? String(ctx.body.seed) : String(Date.now()) + "-" + String(Math.random())
  const rnd = mulberry32(seedFrom(`${knowledgeId}:${JSON.stringify(quotas)}:${seedInput}`))
  const picked: Question[] = []
  const problems: string[] = []
  for (const quota of quotas) {
    const pool = db.questions.filter(
      (question) =>
        subtree.includes(question.knowledge_point_id) &&
        question.status === 'published' &&
        question.difficulty === Number(quota.difficulty) &&
        !picked.some((item) => item.id === question.id),
    )
    if (pool.length < quota.count) {
      problems.push(`难度 ${quota.difficulty} 可用题不足：需要 ${quota.count}，仅 ${pool.length} 道`)
    } else {
      const shuffled = shuffleWithRng(pool, rnd)
      picked.push(...shuffled.slice(0, quota.count))
    }
  }
  // BR-11：合法约束无解返回 200 + 空卷 + 原因，不部分生成
  if (problems.length) {
    return { questions: [], total_count: 0, conflict_reason: problems.join('；') }
  }
  return {
    questions: picked.map((question) => ({
      id: question.id,
      code: question.code,
      question_type: question.question_type,
      stem: question.stem,
      options: uiOptionsToApi(question.options),
      difficulty: question.difficulty,
    })),
    total_count: picked.length,
    conflict_reason: null,
  }
})

route('POST', '/tests', (ctx) => {
  const teacher = requireRole(ctx, 'teacher', 'admin')
  const title = String(ctx.body.title ?? '').trim()
  const questionIds = normalizeAnswer(ctx.body.question_ids)
  const totalScore = num(ctx.body.total_score, 100)
  if (!title) throw new MockError(422, '试卷标题不能为空')
  if (!questionIds.length) throw new MockError(422, '试卷至少包含一道题')
  const questions = questionIds
    .map((id) => db.questionById(id))
    .filter((question): question is Question => Boolean(question))
  if (questions.length !== questionIds.length) throw new MockError(422, '存在无效题目')
  const base = Math.floor(totalScore / questions.length)
  const remainder = totalScore % questions.length
  const test = {
    id: db.nextId('t'),
    course_id: questions[0].course_id,
    title,
    status: 'draft' as const,
    question_ids: questionIds,
    score: base,
    created_at: new Date().toISOString(),
  }
  db.tests.push(test)
  db.appendAudit({
    actor_id: teacher.id,
    actor_name: teacher.display_name,
    actor_role: 'teacher',
    action: 'test.create',
    object_type: 'test',
    object_id: test.id,
    result: 'success',
    detail: `保存试卷草稿「${title}」`,
    created_at: new Date().toISOString(),
  })
  return {
    id: test.id,
    title,
    total_score: totalScore,
    question_count: questions.length,
    status: 'draft',
    questions: questions.map((question, index) => ({
      id: question.id,
      question_id: question.id,
      position: index + 1,
      score: base + (index < remainder ? 1 : 0),
      code: question.code,
      question_type: question.question_type,
      stem: question.stem,
    })),
  }
})

route('GET', '/tests', (ctx) => {
  requireUser(ctx)
  const courseId = ctx.query.course_id
  return db.tests
    .filter((test) => (courseId ? test.course_id === courseId : true))
    .map(paperView)
})

route('GET', '/tests/:id', (ctx) => {
  requireUser(ctx)
  const test = db.tests.find((row) => row.id === ctx.params.id)
  if (!test) throw new MockError(404, '试卷不存在')
  return paperDetail(test)
})

route('POST', '/tests/:id/publish', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const test = db.tests.find((row) => row.id === ctx.params.id)
  if (!test) throw new MockError(404, '试卷不存在')
  test.status = 'published'
  return paperView(test)
})
/* ------------------------------ 作答与判分 ------------------------------ */

route('POST', '/attempts', (ctx) => {
  const user = requireUser(ctx)
  const test = db.tests.find((row) => row.id === String(ctx.body.test_id ?? ''))
  if (!test) throw new MockError(404, '试卷不存在')
  const idempotencyKey = String(ctx.body.idempotency_key ?? '')
  if (!idempotencyKey) throw new MockError(422, '缺少幂等键')
  const cached = db.idempotency[idempotencyKey]
  if (cached && db.attemptResults[cached]) return db.attemptResults[cached]

  const items = Array.isArray(ctx.body.items) ? (ctx.body.items as { question_id: string; answer: string[] }[]) : []
  if (!items.length) throw new MockError(422, '提交内容为空')

  const initial = new Map<string, number>()
  const results: AttemptResult['items'] = []
  let score = 0
  let wrongCreated = 0

  for (const item of items) {
    const question = db.questionById(item.question_id)
    if (!question) continue
    const correct = judge(question, normalizeAnswer(item.answer))
    if (correct) score += test.score
    results.push({
      question_id: question.id,
      is_correct: correct,
      score: correct ? test.score : 0,
      correct_answer: question.correct_answer,
      stem: question.stem,
    })

    const knowledgeId = question.knowledge_point_id
    if (!initial.has(knowledgeId)) initial.set(knowledgeId, masteryOf(user.id, knowledgeId) ?? 0.3)
    setMastery(user.id, knowledgeId, updateMastery(masteryOf(user.id, knowledgeId) ?? 0.3, correct))

    if (!correct) {
      const existing = db.wrongQuestions.find(
        (row) => row.user_id === user.id && row.question_id === question.id,
      )
      if (existing) {
        existing.status = 'open'
        existing.wrong_at = new Date().toISOString()
      } else {
        db.wrongQuestions.push({
          id: db.nextId('w'),
          user_id: user.id,
          question_id: question.id,
          cause: null,
          status: 'open',
          wrong_at: new Date().toISOString(),
          retry_count: 0,
        })
        wrongCreated += 1
      }
    }
  }

  const masteryChanges: AttemptResult['mastery_changes'] = [...initial.entries()].map(
    ([knowledgeId, before]) => {
      const after = masteryOf(user.id, knowledgeId) ?? before
      return {
        knowledge_id: knowledgeId,
        knowledge_name: kpName(knowledgeId),
        before: Number(before.toFixed(4)),
        after: Number(after.toFixed(4)),
        level: classifyMastery(after),
      }
    },
  )

  const totalScore = results.length * test.score
  const attemptId = db.nextId('a')
  const result: AttemptResult = {
    attempt_id: attemptId,
    test_id: test.id,
    test_title: test.title,
    score,
    total_score: totalScore,
    accuracy: totalScore ? Number((score / totalScore).toFixed(4)) : 0,
    items: results,
    mastery_changes: masteryChanges,
    wrong_created: wrongCreated,
    submitted_at: new Date().toISOString(),
  }
  db.attemptResults[attemptId] = result
  db.idempotency[idempotencyKey] = attemptId
  db.attempts.push({
    id: attemptId,
    user_id: user.id,
    test_id: test.id,
    test_title: test.title,
    score,
    total_score: totalScore,
    accuracy: result.accuracy,
    submitted_at: result.submitted_at,
  })
  return result
})

route('GET', '/attempts/:id', (ctx) => {
  requireUser(ctx)
  const result = db.attemptResults[ctx.params.id]
  if (!result) throw new MockError(404, '作答记录不存在（演示数据中只保留本次会话提交的记录）')
  return result
})

route('GET', '/students/:id/attempts', (ctx) => {
  requireUser(ctx)
  const courseId = ctx.query.course_id
  const rows = db.attempts
    .filter((attempt) => attempt.user_id === ctx.params.id && (
      !courseId || db.tests.some((test) => test.id === attempt.test_id && test.course_id === courseId)
    ))
    .sort((a, b) => b.submitted_at.localeCompare(a.submitted_at))
  return paginate(rows, ctx.query)
})

/* ------------------------------ 知识追踪 ------------------------------ */

function replaySequences(observations: number[][], config: TracingConfig): ReplayResult {
  const steps = observations[0]?.length ?? 0
  const trajectory: number[][] = [observations.map(() => config.p_init)]
  for (let t = 0; t < steps; t += 1) {
    const next = observations.map((sequence, index) => {
      const current = trajectory[t][index]
      return updateMastery(current, sequence[t] === 1, {
        p_init: config.p_init,
        p_learn: config.p_learn,
        p_guess: config.p_guess,
        p_slip: config.p_slip,
        p_forget: config.p_forget,
      })
    })
    trajectory.push(next)
  }
  const final = trajectory[trajectory.length - 1]
  return {
    n_students: observations.length,
    n_steps: steps,
    mastery_trajectory: trajectory.map((row) => row.map((value) => Number(value.toFixed(6)))),
    final_mastery: final.map((value) => Number(value.toFixed(6))),
    next_p_correct: final.map((value) =>
      Number(
        (
          value * (1 - config.p_slip) + (1 - value) * config.p_guess
        ).toFixed(6),
      ),
    ),
  }
}

// 与后端当前实现一致：/analytics/replay 不要求登录（W0 联调靶子端点）。
// M1 完成鉴权后会收紧，届时把第四个参数去掉即可。
route('POST', '/analytics/replay', (ctx) => {
  const observations = Array.isArray(ctx.body.observations)
    ? (ctx.body.observations as number[][])
    : []
  if (!observations.length) throw new MockError(422, 'observations 不能为空')
  const lengths = new Set(observations.map((row) => row.length))
  if (lengths.size !== 1) throw new MockError(422, '所有学生的序列长度必须一致')
  const hasInvalid = observations.some((row) => row.some((value) => value !== 0 && value !== 1))
  if (hasInvalid) throw new MockError(422, 'observations 只能取 0 或 1')
  const config = { ...(db.tracingConfigs['c-math'] as TracingConfig) }
  const params = (ctx.body.params ?? {}) as Partial<TracingConfig>
  Object.assign(config, params)
  return replaySequences(observations, config)
}, false)

route('GET', '/knowledge-tracing/config', (ctx) => {
  requireUser(ctx)
  const courseId = ctx.query.course_id ?? 'c-math'
  return db.tracingConfigs[courseId] ?? db.tracingConfigs['c-math']
})

route('PUT', '/knowledge-tracing/config', (ctx) => {
  const user = requireRole(ctx, 'teacher', 'admin')
  const courseId = String(ctx.body.course_id ?? 'c-math')
  const config = db.tracingConfigs[courseId]
  if (!config) throw new MockError(404, '课程不存在')
  const assignment: { key: 'p_init' | 'p_learn' | 'p_guess' | 'p_slip' | 'p_forget' }[] = [
    { key: 'p_init' },
    { key: 'p_learn' },
    { key: 'p_guess' },
    { key: 'p_slip' },
    { key: 'p_forget' },
  ]
  assignment.forEach(({ key }) => {
    if (ctx.body[key] === undefined) return
    const value = num(ctx.body[key], config[key])
    if (value < 0 || value > 1) throw new MockError(422, `${key} 必须在 [0,1]`)
    config[key] = value
  })
  db.appendAudit({
    actor_id: user.id,
    actor_name: user.display_name,
    actor_role: 'teacher',
    action: 'params.update',
    object_type: 'knowledge_tracing_config',
    object_id: courseId,
    result: 'success',
    detail: '更新 BKT 参数',
    created_at: new Date().toISOString(),
  })
  return config
})

route('POST', '/knowledge-tracing/rebuild', (ctx) => {
  requireRole(ctx, 'admin')
  return { rebuilt_students: Object.keys(db.mastery).length, rebuilt_snapshots: 0, idempotent: true }
})

route('GET', '/knowledge-tracing/replay', (ctx) => {
  requireUser(ctx)
  const studentId = ctx.query.student_id ?? ctx.currentUser?.id ?? ''
  const knowledgeId = ctx.query.knowledge_id ?? 'kp-linear'
  return {
    student_id: studentId,
    knowledge_id: knowledgeId,
    knowledge_name: kpName(knowledgeId),
    points: curveFor(studentId, knowledgeId, num(ctx.query.days, 30)),
  }
})

/* ------------------------------ 错题与推荐 ------------------------------ */

function wrongView(row: db.SeedWrong): WrongQuestion {
  const question = db.questionById(row.question_id) as Question
  return {
    id: row.id,
    question,
    knowledge_id: question.knowledge_point_id,
    knowledge_name: kpName(question.knowledge_point_id),
    cause: row.cause,
    status: row.status,
    wrong_at: row.wrong_at,
    mastery: masteryOf(row.user_id, question.knowledge_point_id) ?? 0,
    retry_count: row.retry_count,
  }
}

route('GET', '/wrong-questions', (ctx) => {
  const user = requireUser(ctx)
  const { knowledge_id: knowledgeId, cause, status } = ctx.query
  const scope = user.roles.includes('teacher') || user.roles.includes('admin')
    ? db.wrongQuestions
    : db.wrongQuestions.filter((row) => row.user_id === user.id)
  const rows = scope
    .filter((row) => (knowledgeId ? wrongView(row).knowledge_id === knowledgeId : true))
    .filter((row) => (cause ? row.cause === cause : true))
    .filter((row) => (status ? row.status === status : true))
    .sort((a, b) => b.wrong_at.localeCompare(a.wrong_at))
    .map(wrongView)
  return paginate(rows, ctx.query)
})

route('PUT', '/wrong-questions/:id/cause', (ctx) => {
  const user = requireUser(ctx)
  const row = db.wrongQuestions.find((item) => item.id === ctx.params.id)
  if (!row) throw new MockError(404, '错题不存在')
  if (!user.roles.includes('teacher') && row.user_id !== user.id) {
    throw new MockError(403, '只能归类自己的错题')
  }
  const cause = String(ctx.body.cause ?? '') as CauseCode
  const allowed: CauseCode[] = ['unmastered', 'prerequisite_gap', 'slip', 'lucky_guess', 'trap']
  if (!allowed.includes(cause)) throw new MockError(422, '未知错因')
  row.cause = cause
  return wrongView(row)
})

route('POST', '/wrong-questions/:id/retry', (ctx) => {
  const user = requireUser(ctx)
  const row = db.wrongQuestions.find((item) => item.id === ctx.params.id)
  if (!row) throw new MockError(404, '错题不存在')
  if (row.user_id !== user.id && !user.roles.includes('teacher')) throw new MockError(403, '只能订正自己的错题')
  const question = db.questionById(row.question_id)
  if (!question) throw new MockError(404, '题目不存在')
  const correct = judge(question, normalizeAnswer(ctx.body.answer))
  const before = masteryOf(row.user_id, question.knowledge_point_id) ?? 0.3
  const after = updateMastery(before, correct)
  setMastery(row.user_id, question.knowledge_point_id, after)
  row.retry_count += 1
  if (correct) row.status = 'corrected'
  return {
    is_correct: correct,
    correct_answer: question.correct_answer,
    mastery_change: {
      knowledge_id: question.knowledge_point_id,
      knowledge_name: kpName(question.knowledge_point_id),
      before: Number(before.toFixed(4)),
      after: Number(after.toFixed(4)),
      level: classifyMastery(after),
    },
  }
})

route('GET', '/students/:id/error-stats', (ctx) => {
  requireUser(ctx)
  const courseId = ctx.query.course_id
  const rows = db.wrongQuestions.filter((row) => row.user_id === ctx.params.id && (
    !courseId || db.questionById(row.question_id)?.course_id === courseId
  ))
  const total = rows.length
  const causes: CauseCode[] = ['unmastered', 'prerequisite_gap', 'slip', 'lucky_guess', 'trap']
  const stats: ErrorStats = {
    total,
    by_cause: causes.map((cause) => {
      const count = rows.filter((row) => row.cause === cause).length
      return { cause, count, ratio: total ? Number((count / total).toFixed(3)) : 0 }
    }),
    by_knowledge: Object.entries(
      rows.reduce<Record<string, number>>((acc, row) => {
        const knowledgeId = db.questionById(row.question_id)?.knowledge_point_id ?? ''
        acc[knowledgeId] = (acc[knowledgeId] ?? 0) + 1
        return acc
      }, {}),
    ).map(([knowledgeId, count]) => ({
      knowledge_id: knowledgeId,
      knowledge_name: kpName(knowledgeId),
      count,
    })),
  }
  return stats
})

route('GET', '/students/:id/recommend-next', (ctx) => {
  requireUser(ctx)
  const list = buildRecommendations(ctx.params.id, 1)
  if (!list.length) throw new MockError(404, '当前没有可推荐的题目：可能已掌握全部薄弱知识点')
  return list[0]
})

route('GET', '/recommend', (ctx) => {
  const user = requireUser(ctx)
  return buildRecommendations(user.id, Math.max(1, num(ctx.query.limit, 5)))
})

/* ------------------------------ 学情与分析 ------------------------------ */

route('GET', '/classes/:id/mastery-table', (ctx) => {
  requireUser(ctx)
  const cls = db.classes.find((row) => row.id === ctx.params.id)
  if (!cls) throw new MockError(404, '班级不存在')
  const knowledge = db.knowledgePoints
    .filter((kp) => kp.course_id === cls.course_id)
    .sort((a, b) => a.sort_order - b.sort_order)
    .map((kp) => ({ id: kp.id, name: kp.name }))
  const students = db.classMembers
    .filter((row) => row.class_id === cls.id)
    .map((row) => ({ id: row.user_id, name: db.userById(row.user_id)?.display_name ?? row.user_id }))
  const cells = students.flatMap((student) =>
    knowledge.map((point) => ({
      student_id: student.id,
      knowledge_id: point.id,
      mastery: masteryOf(student.id, point.id),
    })),
  )
  const table: MasteryTable = { class_id: cls.id, class_name: cls.name, knowledge, students, cells }
  return table
})

route('GET', '/students/:id/learning-curve', (ctx) => {
  requireUser(ctx)
  const user = db.userById(ctx.params.id)
  if (!user) throw new MockError(404, '学生不存在')
  const days = num(ctx.query.days, 30)
  const courseId = ctx.query.course_id
  const rows = db.mastery[user.id] ?? {}
  const knowledgeIds = Object.keys(rows).filter((id) => !courseId || db.knowledgePoints.some(
    (point) => point.id === id && point.course_id === courseId,
  ))
  const byKnowledge = knowledgeIds.map((knowledgeId) => ({
    knowledge_id: knowledgeId,
    knowledge_name: kpName(knowledgeId),
    points: curveFor(user.id, knowledgeId, days),
  }))
  const length = byKnowledge[0]?.points.length ?? 0
  const overall: TracingPoint[] = Array.from({ length }, (_, index) => {
    const values = byKnowledge.map((item) => item.points[index]?.mastery ?? 0)
    return {
      date: byKnowledge[0]?.points[index]?.date ?? '',
      mastery: Number((values.reduce((sum, value) => sum + value, 0) / Math.max(1, values.length)).toFixed(3)),
    }
  })
  const curve: LearningCurve = {
    student_id: user.id,
    student_name: user.display_name,
    overall,
    by_knowledge: byKnowledge,
  }
  return curve
})

route('GET', '/classes/:id/grade-summary', (ctx) => {
  requireUser(ctx)
  const cls = db.classes.find((row) => row.id === ctx.params.id)
  if (!cls) throw new MockError(404, '班级不存在')
  const members = db.classMembers.filter((row) => row.class_id === cls.id)
  const ranking = members
    .map((member) => {
      const rows = db.attempts.filter((attempt) => attempt.user_id === member.user_id)
      const average = rows.length
        ? (rows.reduce((sum, attempt) => sum + attempt.accuracy * 100, 0) / rows.length)
        : 0
      return {
        rank: 0,
        student_id: member.user_id,
        name: db.userById(member.user_id)?.display_name ?? member.user_id,
        average_score: Number(average.toFixed(1)),
        attempts: rows.length,
      }
    })
    .sort((a, b) => b.average_score - a.average_score)
    .map((row, index) => ({ ...row, rank: index + 1 }))
  const average = ranking.length
    ? ranking.reduce((sum, row) => sum + row.average_score, 0) / ranking.length
    : 0
  const summary: GradeSummary = {
    class_id: cls.id,
    class_name: cls.name,
    average_score: Number(average.toFixed(1)),
    pass_rate: ranking.length
      ? Number((ranking.filter((row) => row.average_score >= 60).length / ranking.length).toFixed(3))
      : 0,
    student_count: ranking.length,
    ranking,
  }
  return summary
})

route('GET', '/admin/stats', (ctx) => {
  requireRole(ctx, 'admin')
  const masteryValues = Object.values(db.mastery)
    .flatMap((row) => Object.values(row))
    .filter((value): value is number => value !== null)
  return {
    user_count: db.users.length,
    student_count: db.users.filter((user) => user.roles.includes('student')).length,
    teacher_count: db.users.filter((user) => user.roles.includes('teacher')).length,
    admin_count: db.users.filter((user) => user.roles.includes('admin')).length,
    course_count: db.courses.length,
    question_count: db.questions.length,
    attempt_count: db.attempts.length,
    avg_mastery: Number(
      (masteryValues.reduce((sum, value) => sum + value, 0) / Math.max(1, masteryValues.length)).toFixed(4),
    ),
    active_today: 5,
  }
})

route('GET', '/admin/audit-logs', (ctx) => {
  requireRole(ctx, 'admin')
  const { actor, action, from, to } = ctx.query
  const rows = db.auditLogs
    .filter((row) => (actor ? row.actor_name.includes(actor) : true))
    .filter((row) => (action ? row.action.includes(action) : true))
    .filter((row) => (from ? row.created_at >= from : true))
    .filter((row) => (to ? row.created_at <= `${to}T23:59:59.999Z` : true))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
  return paginate<AuditLog>(rows, ctx.query, 12)
})

route('GET', '/admin/params', (ctx) => {
  requireRole(ctx, 'admin')
  return db.systemParams
})

route('PUT', '/admin/params', (ctx) => {
  const user = requireRole(ctx, 'admin')
  const params = db.systemParams as SystemParams
  const body = ctx.body as Partial<SystemParams>
  if (body.thresholds) Object.assign(params.thresholds, body.thresholds)
  if (body.bkt) Object.assign(params.bkt, body.bkt)
  if (body.llm_provider) params.llm_provider = body.llm_provider
  if (body.rate_limit_per_minute) params.rate_limit_per_minute = Number(body.rate_limit_per_minute)
  db.appendAudit({
    actor_id: user.id,
    actor_name: user.display_name,
    actor_role: 'admin',
    action: 'params.update',
    object_type: 'system',
    object_id: null,
    result: 'success',
    detail: '更新系统参数',
    created_at: new Date().toISOString(),
  })
  return params
})

route('GET', '/export/:scope.csv', (ctx) => {
  requireUser(ctx)
  const classId = ctx.query.class_id ?? 'cls-1'
  const cls = db.classes.find((row) => row.id === classId)
  const members = db.classMembers.filter((row) => row.class_id === classId)
  const header = '学生,知识点,掌握度,分档'
  const lines = members.flatMap((member) => {
    const name = db.userById(member.user_id)?.display_name ?? member.user_id
    return Object.entries(db.mastery[member.user_id] ?? {}).map(([knowledgeId, value]) =>
      value === null
        ? `${name},${kpName(knowledgeId)},,无数据`
        : `${name},${kpName(knowledgeId)},${value.toFixed(4)},${classifyMastery(value)}`,
    )
  })
  const csv = `\uFEFF${`${cls?.name ?? '班级'}掌握度导出`}\n${header}\n${lines.join('\n')}`
  return csv
})

route('POST', '/import', (ctx) => {
  requireRole(ctx, 'teacher', 'admin')
  const text = String(ctx.body.csv ?? '')
  const rows = text.split(/\r?\n/).filter((line) => line.trim())
  if (rows.length <= 1) throw new MockError(422, 'CSV 内容为空或缺少表头')
  const errors = rows.slice(1).reduce<{ row: number; message: string }[]>((acc, line, index) => {
    if (line.split(',').length < 4) acc.push({ row: index + 2, message: '列数不足 4 列' })
    return acc
  }, [])
  return { imported: Math.max(0, rows.length - 1 - errors.length), skipped: 0, errors }
})

/* ------------------------------ 分发 ------------------------------ */

export interface MockResponse {
  status: number
  data: unknown
}

/** 非 M2 显式业务码时按状态码回退，与后端 HTTPException 映射保持一致 */
const M2_FALLBACK_CODES: Record<number, M2ErrorCode> = {
  401: 'unauthorized',
  403: 'forbidden',
  404: 'missing_node',
  409: 'duplicate_relation',
  422: 'invalid_format',
}

function m2Envelope(
  code: M2ErrorCode,
  message: string,
  details: Record<string, unknown> = {},
): { error: { code: M2ErrorCode; message: string; details: Record<string, unknown> } } {
  return { error: { code, message, details } }
}

export function handleMock(
  method: string,
  url: string,
  rawBody: unknown,
  query: Record<string, string>,
  authorization?: string,
): MockResponse {
  const path = url.replace(/^\/api\/v1/, '').split('?')[0]
  let body: Record<string, unknown> = {}
  if (typeof rawBody === 'string' && rawBody) {
    try {
      body = JSON.parse(rawBody) as Record<string, unknown>
    } catch {
      body = {}
    }
  } else if (rawBody && typeof rawBody === 'object') {
    body = rawBody as Record<string, unknown>
  }

  const currentUser = resolveUser(authorization)

  for (const item of routes) {
    if (item.method !== method) continue
    const matched = item.regex.exec(path)
    if (!matched) continue
    if (item.auth && !currentUser) {
      return item.m2
        ? { status: 401, data: m2Envelope('unauthorized', '未登录或令牌已失效') }
        : { status: 401, data: { detail: '未登录或令牌已失效' } }
    }
    try {
      const data = item.handler({ params: matched.groups ?? {}, query, body, currentUser })
      return { status: item.status, data }
    } catch (error) {
      if (error instanceof MockM2Error) {
        return { status: error.status, data: m2Envelope(error.code, error.message, error.details) }
      }
      if (error instanceof MockError) {
        if (item.m2) {
          const code = M2_FALLBACK_CODES[error.status] ?? 'invalid_format'
          return { status: error.status, data: m2Envelope(code, error.message) }
        }
        return { status: error.status, data: { detail: error.message } }
      }
      throw error
    }
  }
  return { status: 404, data: { detail: `Mock 尚未实现该接口：${method} ${path}` } }
}
