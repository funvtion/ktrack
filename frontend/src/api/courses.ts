import { del, get, post, put } from './http'
import type {
  Course,
  KnowledgeNode,
  KnowledgePoint,
  KnowledgeSearchItem,
  Page,
  PrerequisiteRelation,
} from './types'

export interface CourseQuery {
  page?: number
  size?: number
  page_size?: number
  keyword?: string
}

export interface KnowledgePointPayload {
  code: string
  name: string
  description?: string
  parent_id?: string | null
  sort_order?: number
}

export const courseApi = {
  list: (query: CourseQuery = {}) => get<Page<Course>>('/courses', { ...query }),
  detail: (id: string) => get<Course>(`/courses/${id}`),
  create: (payload: { code: string; name: string; semester: string }) =>
    post<Course>('/courses', payload),
  update: (id: string, payload: Partial<Course>) => put<Course>(`/courses/${id}`, payload),

  tree: (courseId: string) => get<KnowledgeNode[]>(`/courses/${courseId}/knowledge-points/tree`),
  createPoint: (courseId: string, payload: KnowledgePointPayload) =>
    post<KnowledgePoint>(`/courses/${courseId}/knowledge-points`, payload),
  updatePoint: (id: string, payload: Partial<KnowledgePointPayload>) =>
    put<KnowledgePoint>(`/knowledge-points/${id}`, payload),
  deletePoint: (id: string) => del<{ ok: boolean }>(`/knowledge-points/${id}`),
  addPrerequisite: (courseId: string, knowledgePointId: string, prerequisiteId: string) =>
    post<PrerequisiteRelation>(
      `/courses/${courseId}/knowledge-points/${knowledgePointId}/prerequisites`,
      { prerequisite_id: prerequisiteId },
    ),
  search: (search: string) =>
    get<KnowledgeSearchItem[]>('/knowledge-points', { search }),
}
