import { ApiError } from '@/api/http'
import type { M2ErrorBody, M2ReferenceCount } from '@/api/types'

/** 从统一错误包络中取出 M2 业务错误；旧接口的 detail 字符串返回 null */
export function m2ErrorOf(err: unknown): M2ErrorBody | null {
  if (!(err instanceof ApiError)) return null
  const body = (err.detail as { error?: M2ErrorBody } | null)?.error
  return body && typeof body.code === 'string' ? body : null
}

const REFERENCE_LABELS: Record<string, string> = {
  children: '子节点',
  questions: '题目',
  attempts: '作答记录',
  test_questions: '试卷题目',
  mastery_snapshots: '掌握度快照',
  recommendations: '推荐记录',
  classes: '班级',
  knowledge_points: '知识点',
  tests: '试卷',
}

/** 引用按 [{code,count}] 原样逐条展示，不合并、不求和 */
export function formatReferences(references?: M2ReferenceCount[]): string {
  if (!references?.length) return ''
  return references
    .map((item) => `${REFERENCE_LABELS[item.code] ?? item.code} ${item.count}`)
    .join('、')
}

/** 把 M2 业务错误转成页面文案；无法识别时回退后端 message */
export function m2ErrorMessage(m2: M2ErrorBody): string {
  switch (m2.code) {
    case 'invalid_format':
      return '请求参数格式不正确'
    case 'unauthorized':
      return '登录状态已失效，请重新登录'
    case 'forbidden':
      return '没有权限，或课程/知识点不存在'
    case 'missing_node':
      return '知识点不存在或已被删除'
    case 'cross_course':
      return '不允许跨课程建立关系'
    case 'duplicate_relation': {
      const index = m2.details.edge_index
      if (index === null) return '整批原子写入冲突，无法定位到具体边'
      if (typeof index === 'number') return `第 ${index + 1} 条前驱边已存在（下标 ${index}）`
      return '该前驱关系已存在'
    }
    case 'prerequisite_cycle':
      return '添加后形成循环依赖'
    case 'course_code_exists':
      return `课程编码 ${m2.details.course_code ?? ''} 已存在`
    case 'course_has_references':
      return `课程仍有关联数据：${formatReferences(m2.details.references)}，无法删除`
    case 'kp_code_exists':
      return `知识点编码 ${m2.details.kp_code ?? ''} 在本课程已存在`
    case 'kp_has_references':
      return `知识点仍被引用：${formatReferences(m2.details.references)}，无法删除`
    case 'invalid_parent':
      return '父节点不存在或不属于本课程'
    case 'tree_cycle':
      return '父节点变更会形成树环，请换一个父节点'
    default:
      return m2.message
  }
}
