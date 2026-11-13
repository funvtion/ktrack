import { del, get, post } from './http'
import type { ClassGroup, ClassMember, InviteCode } from './types'

export const classApi = {
  list: (courseId?: string) => get<ClassGroup[]>('/classes', { course_id: courseId }),
  create: (payload: { course_id: string; name: string }) => post<ClassGroup>('/classes', payload),
  join: (code: string) => post<ClassGroup | null>('/classes/join', { code }),
  members: (classId: string) => get<ClassMember[]>(`/classes/${classId}/members`),
  removeMember: (classId: string, userId: string) =>
    del<{ ok: boolean }>(`/classes/${classId}/members/${userId}`),
  inviteCodes: (classId: string) => get<InviteCode[]>(`/classes/${classId}/invite-codes`),
  createInvite: (classId: string) => post<InviteCode>(`/classes/${classId}/invite-codes`, {}),
  revokeInvite: (code: string) => del<{ ok: boolean }>(`/invite-codes/${code}`),
}
