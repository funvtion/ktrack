/**
 * Mock 层冒烟测试（仅本地验证用，不进构建产物）。
 * 用 esbuild 打包后由 node 运行，验证登录、鉴权、组卷无解、判分、BKT 更新、幂等、权限。
 */

import { handleMock } from '../src/api/mock/handlers'
import { parseObservations } from '../src/utils/sequence'
import { optionLine } from '../src/utils/option'

let failures = 0

function check(name: string, condition: boolean, detail = ''): void {
  if (condition) {
    console.log(`  PASS  ${name}`)
  } else {
    failures += 1
    console.log(`  FAIL  ${name}  ${detail}`)
  }
}

function call(
  method: string,
  url: string,
  body?: unknown,
  token = '',
): { status: number; data: unknown } {
  const [path, search] = url.split('?')
  const query: Record<string, string> = {}
  new URLSearchParams(search ?? '').forEach((value, key) => {
    query[key] = value
  })
  return handleMock(
    method,
    path,
    body === undefined ? '' : JSON.stringify(body),
    query,
    token ? `Bearer ${token}` : undefined,
  )
}

console.log('KTrack mock smoke test')

const badLogin = call('POST', '/api/v1/auth/login', { username: 'student_demo', password: 'wrong-pass' })
check('错误口令返回 401', badLogin.status === 401, JSON.stringify(badLogin))

const login = call('POST', '/api/v1/auth/login', {
  username: 'student_demo',
  password: 'KTrackDemo123!',
})
const loginData = login.data as { access_token: string; refresh_token: string }
check(
  '学生登录成功（只返回令牌，不含 user）',
  login.status === 200 && Boolean(loginData.access_token) && !('user' in loginData),
)

const studentToken = loginData.access_token

const teacherLogin = call('POST', '/api/v1/auth/login', {
  username: 'teacher_demo',
  password: 'KTrackDemo123!',
})
const teacherToken = (teacherLogin.data as { access_token: string }).access_token

const me = call('GET', '/api/v1/users/me', undefined, studentToken)
const meData = me.data as { roles: string[]; classes: unknown[] }
check('GET /users/me 返回角色与班级', meData.roles.includes('student') && Array.isArray(meData.classes))

const anonymous = call('GET', '/api/v1/users/me')
check('未带令牌返回 401', anonymous.status === 401)

const tree = call('GET', '/api/v1/courses/c-math/knowledge-points', undefined, studentToken)
const treeData = tree.data as {
  course_id: string
  nodes: { name: string; mastery: number | null; children: unknown[] }[]
}
check(
  '知识点树返回 3 个根节点且带 course_id',
  treeData.course_id === 'c-math' && treeData.nodes.length === 3,
  `实际 ${treeData.nodes?.length}`,
)
check('本轮 mastery 为 null（不伪造 0）', treeData.nodes[0]?.mastery === null)

const questions = call('GET', '/api/v1/questions?course_id=c-math&page_size=100', undefined, studentToken)
const questionPage = questions.data as { total: number; page_size: number; items: { id: string }[] }
check('题库返回 17 道题（page_size 分页）', questionPage.total === 17 && questionPage.page_size === 100, `实际 ${questionPage.total}`)

const impossible = call('POST', '/api/v1/tests/generate', {
  knowledge_point_id: 'kp-ratio',
  difficulty_quotas: [{ difficulty: 5, count: 9 }],
}, teacherToken)
check(
  '组卷无解返回 200 + conflict_reason，且空卷（BR-11）',
  impossible.status === 200 &&
    (impossible.data as { questions: unknown[]; conflict_reason: string }).questions.length === 0 &&
    String((impossible.data as { conflict_reason: string }).conflict_reason).includes('不足'),
  JSON.stringify(impossible.data),
)

const generated = call('POST', '/api/v1/tests/generate', {
  knowledge_point_id: 'kp-linear',
  difficulty_quotas: [
    { difficulty: 1, count: 2 },
    { difficulty: 2, count: 1 },
  ],
}, teacherToken)
const generatedData = generated.data as {
  questions: { id: string }[]
  total_count: number
  conflict_reason: string | null
}
check(
  '组卷成功且题量匹配',
  generated.status === 200 && generatedData.total_count === 3 && generatedData.conflict_reason === null,
)
check('组卷结果无重复', new Set(generatedData.questions.map((q) => q.id)).size === generatedData.questions.length)

const firstQuestionId = generatedData.questions[0].id

const attempt = call(
  'POST',
  '/api/v1/attempts',
  {
    test_id: 't-1',
    idempotency_key: 'smoke-key-1',
    items: [
      // q-linear-2 是填空题，参考答案 4 → 答对应得 10 分
      { question_id: 'q-linear-2', answer: ['4'] },
      // q-quad-1 参考答案 3 → 故意答错
      { question_id: 'q-quad-1', answer: ['999'] },
    ],
  },
  studentToken,
)
const attemptData = attempt.data as {
  attempt_id: string
  score: number
  total_score: number
  mastery_changes: { before: number; after: number }[]
  wrong_created: number
}
check('提交作答返回判分结果', attempt.status === 200 && attemptData.attempt_id.startsWith('a-'))
check('判分正确：1 对 1 错得 10 分', attemptData.score === 10 && attemptData.total_score === 20, `实际 ${attemptData.score}/${attemptData.total_score}`)
check('掌握度发生变化', attemptData.mastery_changes.length > 0)
check('答错自动生成错题', attemptData.wrong_created >= 1)
check('生成的题目 id 可用', typeof firstQuestionId === 'string')

const replay = call(
  'POST',
  '/api/v1/attempts',
  {
    test_id: 't-1',
    idempotency_key: 'smoke-key-1',
    items: [{ question_id: firstQuestionId, answer: ['2'] }],
  },
  studentToken,
)
check(
  '同一幂等键回放首次结果',
  (replay.data as { attempt_id: string }).attempt_id === attemptData.attempt_id,
)

const wrongList = call('GET', '/api/v1/wrong-questions?size=50', undefined, studentToken)
check('错题本可查询', wrongList.status === 200 && (wrongList.data as { total: number }).total > 0)

const recommend = call('GET', '/api/v1/recommend?limit=5', undefined, studentToken)
const recommendData = recommend.data as { reason: string; provider: string }[]
check('推荐返回理由与 Provider', recommendData.length > 0 && recommendData[0].reason.length > 10)
check('默认 Provider 为 template', recommendData[0].provider === 'template')

const table = call('GET', '/api/v1/classes/cls-1/mastery-table', undefined, studentToken)
const tableData = table.data as { students: unknown[]; knowledge: unknown[]; cells: unknown[] }
check(
  '班级矩阵 6 学生 × 8 知识点',
  tableData.students.length === 6 && tableData.knowledge.length === 8 && tableData.cells.length === 48,
)

const forbidden = call('GET', '/api/v1/admin/stats', undefined, studentToken)
check('学生访问管理员接口返回 403', forbidden.status === 403)

const adminLogin = call('POST', '/api/v1/auth/login', {
  username: 'admin_demo',
  password: 'KTrackDemo123!',
})
const adminToken = (adminLogin.data as { access_token: string }).access_token
const stats = call('GET', '/api/v1/admin/stats', undefined, adminToken)
check('管理员可读看板', stats.status === 200 && (stats.data as { user_count: number }).user_count >= 8)

const csv = call('GET', '/api/v1/export/class.csv?class_id=cls-1', undefined, adminToken)
check('CSV 导出含 BOM 与表头', typeof csv.data === 'string' && csv.data.startsWith('\uFEFF'))

const joinAgain = call('POST', '/api/v1/classes/join', { code: 'KT2026' }, studentToken)
check('重复加入班级返回 409', joinAgain.status === 409)

/* ------------------------- W0 存量缺陷回归 ------------------------- */

console.log('\n[序列解析：缺失项不得静默转 0]')
const emptyInput = parseObservations('   ')
check('空输入被拒绝', !emptyInput.ok && emptyInput.message.includes('请输入'))

const hole = parseObservations('1,,0')
check(
  '1,,0 明确报错并定位到第 1 行第 2 项',
  !hole.ok && hole.message.includes('第 1 行第 2 项为空'),
  JSON.stringify(hole),
)

const illegal = parseObservations('2,1')
check('非 0/1 被拒绝', !illegal.ok && illegal.message.includes('只允许 0'))

const ragged = parseObservations('1,1,0\n1,0')
check('行长度不一致被拒绝', !ragged.ok && ragged.message.includes('不一致'))

const blankLine = parseObservations('1,1\n\n0,1')
check('中间空行被拒绝', !blankLine.ok && blankLine.message.includes('空行'))

const trailing = parseObservations('1,1,0,1\r\n0,0,1,0\r\n')
check(
  '尾部换行被忽略且解析出 2×4',
  trailing.ok && trailing.sequences.length === 2 && trailing.steps === 4 && trailing.sequences[0][0] === 1,
  JSON.stringify(trailing),
)

console.log('\n[重放端点：未登录可用，数值与 docs/09 一致]')
const replayResponse = call('POST', '/api/v1/analytics/replay', { observations: [[1, 0], [1, 1]] })
const replayData = replayResponse.data as {
  n_students: number
  n_steps: number
  mastery_trajectory: number[][]
  final_mastery: number[]
  next_p_correct: number[]
}
check('未登录也能调用（与后端当前实现一致）', replayResponse.status === 200)
check('轨迹行数 = 步数 + 1', replayData.mastery_trajectory.length === 3)
check(
  '第 0 行等于先验 0.3',
  replayData.mastery_trajectory[0].every((value) => Math.abs(value - 0.3) < 1e-9),
)
check(
  '最终掌握度与 docs/09 示例一致',
  Math.abs(replayData.final_mastery[0] - 0.399665) < 1e-4 &&
    Math.abs(replayData.final_mastery[1] - 0.938334) < 1e-4,
  JSON.stringify(replayData.final_mastery),
)
check(
  'next_p_correct 与 docs/09 示例一致',
  Math.abs(replayData.next_p_correct[0] - 0.479765) < 1e-4 &&
    Math.abs(replayData.next_p_correct[1] - 0.856834) < 1e-4,
  JSON.stringify(replayData.next_p_correct),
)

/* ------------------------- 复审：C 的两项缺陷 ------------------------- */

console.log('\n[复审 C：无前缀选项与子树组卷]')
const rawCreated = call('POST', '/api/v1/questions', {
  course_id: 'c-math',
  knowledge_point_id: 'kp-alg',
  code: 'Q-RAW-1',
  question_type: 'single_choice',
  stem: '无前缀选项题',
  difficulty: 1,
  options: { choices: ['x=1', 'x=2'] },
  correct_answer: { choice: 'x=2' },
}, teacherToken)
check('无前缀选项创建成功', rawCreated.status === 200, JSON.stringify(rawCreated.data))

const rawList = call('GET', '/api/v1/questions?course_id=c-math&code=Q-RAW-1&page_size=10', undefined, teacherToken)
const rawItem = (rawList.data as { items: { correct_answer: { choice?: string } }[] }).items[0]
check('无前缀选项的正确答案不丢失', rawItem?.correct_answer.choice === 'x=2', JSON.stringify(rawItem?.correct_answer))

const subtreeGen = call('POST', '/api/v1/tests/generate', {
  knowledge_point_id: 'kp-alg',
  difficulty_quotas: [{ difficulty: 1, count: 2 }],
}, teacherToken)
const subtreeData = subtreeGen.data as { total_count: number; conflict_reason: string | null }
check(
  '父知识点组卷包含后代题目（BR-08）',
  subtreeGen.status === 200 && subtreeData.total_count === 2 && subtreeData.conflict_reason === null,
  JSON.stringify(subtreeData),
)

/* ------------------------- 复审 2：编辑选项与重抽随机性 ------------------------- */

console.log('\n[复审 2：编辑选项与重抽随机性]')
check('未改动的 raw 原样保留', optionLine({ key: 'B', text: 'Rome', raw: 'Rome' }) === 'Rome')
check('编辑后的选项不再回写旧 raw', optionLine({ key: 'B', text: 'Milan', raw: 'Rome' }) === 'B. Milan')

const picks = new Set<string>()
for (let i = 0; i < 32; i += 1) {
  const replay = call('POST', '/api/v1/tests/generate', {
    knowledge_point_id: 'kp-linear',
    difficulty_quotas: [{ difficulty: 1, count: 1 }],
  }, teacherToken)
  const data = replay.data as { questions: { id: string }[] }
  if (data.questions[0]) picks.add(data.questions[0].id)
}
check('相同条件重抽 32 次能抽到不同题', picks.size >= 2, `实际 ${picks.size} 种`)

/* ------------------------- M2 前驱写入：契约同步回归 ------------------------- */

console.log('\n[M2 前驱写入：新路径、201 响应与统一错误包络]')

type M2Body = {
  error?: { code?: string; message?: string; details?: { cycle_path?: string[] } }
}

const prereqCreated = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-quad/prerequisites', {
  prerequisite_id: 'kp-func',
}, teacherToken)
const prereqCreatedData = prereqCreated.data as {
  course_id: string
  knowledge_point_id: string
  prerequisite_id: string
}
check(
  '课程级新路径返回 201 与 PrerequisiteOut 字段',
  prereqCreated.status === 201 &&
    prereqCreatedData.course_id === 'c-math' &&
    prereqCreatedData.knowledge_point_id === 'kp-quad' &&
    prereqCreatedData.prerequisite_id === 'kp-func',
  JSON.stringify(prereqCreated),
)

const prereqDuplicate = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-quad/prerequisites', {
  prerequisite_id: 'kp-func',
}, teacherToken)
check(
  '重复边返回 409 duplicate_relation',
  prereqDuplicate.status === 409 &&
    (prereqDuplicate.data as M2Body).error?.code === 'duplicate_relation',
  JSON.stringify(prereqDuplicate.data),
)

const prereqSelfLoop = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-ineq/prerequisites', {
  prerequisite_id: 'kp-ineq',
}, teacherToken)
const selfLoopPath = (prereqSelfLoop.data as M2Body).error?.details?.cycle_path
check(
  '自环返回 422 prerequisite_cycle 且 cycle_path 为 [kp-ineq, kp-ineq]',
  prereqSelfLoop.status === 422 &&
    (prereqSelfLoop.data as M2Body).error?.code === 'prerequisite_cycle' &&
    JSON.stringify(selfLoopPath) === JSON.stringify(['kp-ineq', 'kp-ineq']),
  JSON.stringify(prereqSelfLoop.data),
)

const prereqIndirect = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-alg/prerequisites', {
  prerequisite_id: 'kp-quad',
}, teacherToken)
const indirectPath = (prereqIndirect.data as M2Body).error?.details?.cycle_path
check(
  '间接成环路径首尾闭合（kp-alg → kp-quad → kp-linear → kp-alg）',
  prereqIndirect.status === 422 &&
    JSON.stringify(indirectPath) === JSON.stringify(['kp-alg', 'kp-quad', 'kp-linear', 'kp-alg']),
  JSON.stringify(prereqIndirect.data),
)

const prereqCrossCourse = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-quad/prerequisites', {
  prerequisite_id: 'kp-set',
}, teacherToken)
check(
  '跨课程返回 422 cross_course',
  prereqCrossCourse.status === 422 &&
    (prereqCrossCourse.data as M2Body).error?.code === 'cross_course',
  JSON.stringify(prereqCrossCourse.data),
)

const prereqMissing = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-quad/prerequisites', {
  prerequisite_id: 'kp-nope',
}, teacherToken)
check(
  '节点不存在返回 404 missing_node',
  prereqMissing.status === 404 &&
    (prereqMissing.data as M2Body).error?.code === 'missing_node',
  JSON.stringify(prereqMissing.data),
)

const prereqAnonymous = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-quad/prerequisites', {
  prerequisite_id: 'kp-ratio',
})
check(
  '未登录返回 401 unauthorized 包络',
  prereqAnonymous.status === 401 &&
    (prereqAnonymous.data as M2Body).error?.code === 'unauthorized',
  JSON.stringify(prereqAnonymous.data),
)

const prereqForbidden = call('POST', '/api/v1/courses/c-math/knowledge-points/kp-quad/prerequisites', {
  prerequisite_id: 'kp-ratio',
}, studentToken)
check(
  '学生写入返回 403 forbidden 包络',
  prereqForbidden.status === 403 &&
    (prereqForbidden.data as M2Body).error?.code === 'forbidden',
  JSON.stringify(prereqForbidden.data),
)

/* ------------------------- 课程与知识点真实接口回归 ------------------------- */

console.log('\n[课程与知识点：列表/详情/树/搜索/CRUD/删除保护]')

const teacherCourses = call('GET', '/api/v1/courses?page=1&page_size=20', undefined, teacherToken)
const teacherCoursePage = teacherCourses.data as {
  items: { code: string; knowledge_count?: number }[]
  total: number
  page_size: number
}
check(
  '教师课程列表分页且不含统计字段',
  teacherCourses.status === 200 &&
    teacherCoursePage.total === 2 &&
    teacherCoursePage.page_size === 20 &&
    teacherCoursePage.items.every((course) => !('knowledge_count' in course)),
  JSON.stringify(teacherCoursePage),
)

const filteredCourses = call('GET', '/api/v1/courses?q=函数', undefined, teacherToken)
check(
  '课程列表 q 过滤',
  filteredCourses.status === 200 &&
    (filteredCourses.data as { items: { code: string }[] }).items[0]?.code === 'FUNC-ADV',
  JSON.stringify(filteredCourses.data),
)

const studentCourses = call('GET', '/api/v1/courses', undefined, studentToken)
check(
  '学生仅见所在班级课程',
  studentCourses.status === 200 &&
    (studentCourses.data as { total: number; items: { code: string }[] }).total === 1 &&
    (studentCourses.data as { items: { code: string }[] }).items[0]?.code === 'MATH-DEMO',
  JSON.stringify(studentCourses.data),
)

const courseDetail = call('GET', '/api/v1/courses/c-math', undefined, teacherToken)
const courseDetailData = courseDetail.data as {
  knowledge_point_count: number
  question_count: number
  class_count: number
  created_at: string
  knowledge_count?: number
}
check(
  '课程详情统计口径与字段名',
  courseDetail.status === 200 &&
    courseDetailData.knowledge_point_count === 8 &&
    courseDetailData.question_count === 18 &&
    courseDetailData.class_count === 2 &&
    Boolean(courseDetailData.created_at) &&
    !('knowledge_count' in courseDetailData),
  JSON.stringify(courseDetailData),
)

const forbiddenCourse = call('GET', '/api/v1/courses/c-func', undefined, studentToken)
check(
  '学生读非班级课程返回 403 forbidden',
  forbiddenCourse.status === 403 &&
    (forbiddenCourse.data as M2Body).error?.code === 'forbidden',
  JSON.stringify(forbiddenCourse.data),
)

const kpSearch = call('GET', '/api/v1/knowledge-points/search?course_id=c-math&limit=5', undefined, teacherToken)
const kpSearchData = kpSearch.data as {
  items: { code: string; children?: unknown; course_id?: string }[]
  total: number
}
check(
  '知识点搜索 course_id 必填、limit 生效且不返回 children/course_id',
  kpSearch.status === 200 &&
    kpSearchData.items.length === 5 &&
    kpSearchData.total === 5 &&
    kpSearchData.items.every((item) => !('children' in item) && !('course_id' in item)),
  JSON.stringify(kpSearchData),
)

const kpSearchMissingCourse = call('GET', '/api/v1/knowledge-points/search', undefined, teacherToken)
check(
  '搜索缺 course_id 返回 422 invalid_format',
  kpSearchMissingCourse.status === 422 &&
    (kpSearchMissingCourse.data as M2Body).error?.code === 'invalid_format',
  JSON.stringify(kpSearchMissingCourse.data),
)

const directPrereq = call('GET', '/api/v1/knowledge-points/kp-quad/prerequisites', undefined, teacherToken)
const directPrereqData = directPrereq.data as {
  knowledge_point_id: string
  items: { id: string; code: string; name: string }[]
}
check(
  '直接前驱只返回 {id,code,name}',
  directPrereq.status === 200 &&
    directPrereqData.knowledge_point_id === 'kp-quad' &&
    directPrereqData.items.some((item) => item.id === 'kp-linear') &&
    directPrereqData.items.every((item) => Boolean(item.code) && Boolean(item.name)),
  JSON.stringify(directPrereqData),
)

const createdKp = call('POST', '/api/v1/knowledge-points', {
  course_id: 'c-math',
  code: 'TEST-NEW',
  name: '新知识点',
  parent_id: 'kp-alg',
  sort_order: 90,
}, teacherToken)
const createdKpData = createdKp.data as { id: string; code: string; parent_id: string }
check(
  '新增知识点 201 且父节点同课',
  createdKp.status === 201 &&
    createdKpData.code === 'TEST-NEW' &&
    createdKpData.parent_id === 'kp-alg',
  JSON.stringify(createdKp.data),
)

const duplicateKp = call('POST', '/api/v1/knowledge-points', {
  course_id: 'c-math',
  code: 'TEST-NEW',
  name: '重复编码',
}, teacherToken)
check(
  '同课重复知识点编码 409 kp_code_exists',
  duplicateKp.status === 409 &&
    (duplicateKp.data as M2Body).error?.code === 'kp_code_exists',
  JSON.stringify(duplicateKp.data),
)

const invalidParent = call('POST', '/api/v1/knowledge-points', {
  course_id: 'c-math',
  code: 'TEST-BAD-PARENT',
  name: '跨课父节点',
  parent_id: 'kp-set',
}, teacherToken)
check(
  '跨课程父节点 422 invalid_parent',
  invalidParent.status === 422 &&
    (invalidParent.data as M2Body).error?.code === 'invalid_parent',
  JSON.stringify(invalidParent.data),
)

const treeCycle = call('PUT', '/api/v1/knowledge-points/kp-alg', {
  parent_id: createdKpData.id,
}, teacherToken)
check(
  '父节点移动到自身后代 422 tree_cycle 且 details 无路径',
  treeCycle.status === 422 &&
    (treeCycle.data as M2Body).error?.code === 'tree_cycle' &&
    (treeCycle.data as { error?: { details?: { knowledge_point_id?: string } } }).error?.details
      ?.knowledge_point_id === 'kp-alg',
  JSON.stringify(treeCycle.data),
)

const updatedKp = call('PUT', `/api/v1/knowledge-points/${createdKpData.id}`, {
  name: '新知识点-改',
  sort_order: 95,
}, teacherToken)
check(
  '编辑知识点名称/排序 200',
  updatedKp.status === 200 &&
    (updatedKp.data as { name: string; sort_order: number }).name === '新知识点-改' &&
    (updatedKp.data as { sort_order: number }).sort_order === 95,
  JSON.stringify(updatedKp.data),
)

const deletedKp = call('DELETE', `/api/v1/knowledge-points/${createdKpData.id}`, undefined, teacherToken)
check('无引用知识点删除 204', deletedKp.status === 204, JSON.stringify(deletedKp.data))

const deleteReferencedKp = call('DELETE', '/api/v1/knowledge-points/kp-linear', undefined, teacherToken)
check(
  '被引用知识点删除 409 kp_has_references 且列出类型',
  deleteReferencedKp.status === 409 &&
    (deleteReferencedKp.data as M2Body).error?.code === 'kp_has_references' &&
    ((deleteReferencedKp.data as { error?: { details?: { references?: { code: string }[] } } })
      .error?.details?.references?.length ?? 0) > 0,
  JSON.stringify(deleteReferencedKp.data),
)

const deleteReferencedCourse = call('DELETE', '/api/v1/courses/c-math', undefined, teacherToken)
const courseRefCodes =
  (deleteReferencedCourse.data as { error?: { details?: { references?: { code: string }[] } } })
    .error?.details?.references?.map((item) => item.code) ?? []
check(
  '有引用课程删除 409 course_has_references',
  deleteReferencedCourse.status === 409 &&
    (deleteReferencedCourse.data as M2Body).error?.code === 'course_has_references' &&
    courseRefCodes.includes('classes') &&
    courseRefCodes.includes('knowledge_points') &&
    courseRefCodes.includes('questions'),
  JSON.stringify(deleteReferencedCourse.data),
)

const createdCourse = call('POST', '/api/v1/courses', {
  code: 'TMP-2027',
  name: '临时课程',
  semester: '2027春',
}, teacherToken)
const createdCourseData = createdCourse.data as { id: string; code: string }
check(
  '创建课程 201 且创建人即负责人',
  createdCourse.status === 201 && createdCourseData.code === 'TMP-2027',
  JSON.stringify(createdCourse.data),
)

const emptyCourseDelete = call('DELETE', `/api/v1/courses/${createdCourseData.id}`, undefined, teacherToken)
check('空课程删除 204', emptyCourseDelete.status === 204, JSON.stringify(emptyCourseDelete.data))

const duplicateCourse = call('POST', '/api/v1/courses', {
  code: 'MATH-DEMO',
  name: '重复课程',
  semester: '2027春',
}, teacherToken)
check(
  '重复课程编码 409 course_code_exists',
  duplicateCourse.status === 409 &&
    (duplicateCourse.data as M2Body).error?.code === 'course_code_exists',
  JSON.stringify(duplicateCourse.data),
)

console.log(failures === 0 ? '\nALL PASS' : `\n${failures} FAILED`)