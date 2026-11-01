import { download, get, post, put } from './http'
import type { AdminStats, AdminUser, AuditLog, Page, Role, SystemParams } from './types'

export interface AuditQuery {
  page?: number
  size?: number
  actor?: string
  action?: string
  from?: string
  to?: string
}

export interface ImportReport {
  imported: number
  skipped: number
  errors: { row: number; message: string }[]
}

export const adminApi = {
  users: (query: { page?: number; size?: number; keyword?: string; role?: Role } = {}) =>
    get<Page<AdminUser>>('/users', { ...query }),
  setRole: (userId: string, role: Role) => put<AdminUser>(`/users/${userId}/role`, { role }),

  stats: () => get<AdminStats>('/admin/stats'),
  auditLogs: (query: AuditQuery = {}) => get<Page<AuditLog>>('/admin/audit-logs', { ...query }),
  params: () => get<SystemParams>('/admin/params'),
  updateParams: (payload: Partial<SystemParams>) => put<SystemParams>('/admin/params', payload),

  exportCsv: (scope: string, classId: string) =>
    download(`/export/${scope}.csv?class_id=${encodeURIComponent(classId)}`, `ktrack-${scope}-${classId}.csv`),
  importCsv: (csv: string) => post<ImportReport>('/import', { csv }),
}
