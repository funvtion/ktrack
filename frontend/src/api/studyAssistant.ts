import { get, post } from './http'

export type StudentIntent = 'example' | 'wrong' | 'mastery' | 'review'
export interface AssistantState { blocked: boolean; configured: boolean }
export interface StudyExample {
  id: string
  stem: string
  course_id: string
  course_name: string
  knowledge_point_name: string
}
interface Answer { answer: string }

export const studyAssistantApi = {
  state: () => get<AssistantState>('/student/assistant/state'),
  examples: () => get<StudyExample[]>('/student/assistant/examples'),
  students: (classId: string) => get<{ id: string; name: string }[]>(`/teacher/assistant/classes/${classId}/students`),
  student: (intent: StudentIntent, itemId?: string, signal?: AbortSignal) =>
    post<Answer>('/student/assistant', { intent, item_id: itemId }, { timeout: 30000, signal }),
  teacher: (classId: string, studentId: string | undefined, question: string, signal?: AbortSignal) =>
    post<Answer>('/teacher/assistant', { class_id: classId, student_id: studentId, question }, { timeout: 30000, signal }),
}
