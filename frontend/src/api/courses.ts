import { del, get, post, put } from './http'
import type {
  Course,
  CourseCreatePayload,
  CourseDetail,
  CourseUpdatePayload,
  KnowledgePoint,
  KnowledgePointCreatePayload,
  KnowledgePointPrerequisites,
  KnowledgePointUpdatePayload,
  KnowledgeSearchResult,
  KnowledgeTree,
  Page,
  PrerequisiteRelation,
} from './types'

export interface CourseQuery {
  page?: number
  page_size?: number
  semester?: string
  q?: string
}

export interface KnowledgeSearchQuery {
  course_id: string
  q?: string
  limit?: number
}

export const courseApi = {
  list: (query: CourseQuery = {}) => get<Page<Course>>('/courses', { ...query }),
  teaching: () =>
    get<(Pick<Course, 'code' | 'name' | 'semester'> & { course_id: string })[]>('/users/me/teaching-courses'),
  detail: (id: string) => get<CourseDetail>(`/courses/${id}`),
  create: (payload: CourseCreatePayload) => post<Course>('/courses', payload),
  update: (id: string, payload: CourseUpdatePayload) =>
    put<Course>(`/courses/${id}`, payload),
  remove: (id: string) => del<void>(`/courses/${id}`),

  tree: (courseId: string) => get<KnowledgeTree>(`/courses/${courseId}/knowledge-points`),
  search: (query: KnowledgeSearchQuery) =>
    get<KnowledgeSearchResult>('/knowledge-points/search', { ...query }),
  prerequisites: (knowledgePointId: string) =>
    get<KnowledgePointPrerequisites>(`/knowledge-points/${knowledgePointId}/prerequisites`),
  createPoint: (payload: KnowledgePointCreatePayload) =>
    post<KnowledgePoint>('/knowledge-points', payload),
  updatePoint: (id: string, payload: KnowledgePointUpdatePayload) =>
    put<KnowledgePoint>(`/knowledge-points/${id}`, payload),
  deletePoint: (id: string) => del<void>(`/knowledge-points/${id}`),
  addPrerequisite: (courseId: string, knowledgePointId: string, prerequisiteId: string) =>
    post<PrerequisiteRelation>(
      `/courses/${courseId}/knowledge-points/${knowledgePointId}/prerequisites`,
      { prerequisite_id: prerequisiteId },
    ),
}
