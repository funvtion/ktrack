/** 管理员基础包的真实 DTO；与 M4 契约类型独立维护。 */
import type { Role } from './types'

export interface AdminUserRow {
  id: string
  username: string
  display_name: string
  roles: Role[]
  classes: string[]
  is_active: boolean
  created_at: string
}

export interface AdminBasicStats {
  user_count: number
  student_count: number
  teacher_count: number
  admin_count: number
  course_count: number
  knowledge_point_count: number
  class_count: number
  question_count: number
  attempt_count: number | null
  avg_mastery: number | null
  active_today: number | null
  generated_at: string
}

export interface AdminRoleResult {
  id: string
  username: string
  display_name: string
  roles: Role[]
  classes: { id: string; name: string }[]
}

export interface AdminAuditLog {
  id: number
  actor_id: string | null
  actor_name: string
  actor_role: Role | 'system' | null
  action: string
  object_type: string
  object_id: string | null
  result: 'success' | 'failure' | null
  detail: string
  created_at: string
}
