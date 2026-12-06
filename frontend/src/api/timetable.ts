import { del, get, post, put } from './http'

export interface PersonOption { id: string; name: string }
export interface Homeroom { id: string; name: string; semester: string }
export interface CourseGroup extends Homeroom {
  course_name: string
  teachers: PersonOption[]
}
export interface Lesson {
  id: string
  homeroom_id: string
  homeroom_name: string
  class_id: string
  class_name: string
  course_name: string
  semester: string
  weekday: number
  period: number
  teachers: PersonOption[]
}

const adminRoom = (id: string) => `/admin/homerooms/${id}`
const slot = (id: string, weekday: number, period: number) =>
  `${adminRoom(id)}/timetable/${weekday}/${period}`

export const timetableApi = {
  rooms: () => get<Homeroom[]>('/homerooms'),
  room: (id: string) => get<Lesson[]>(`/homerooms/${id}/timetable`),
  teacher: () => get<Lesson[]>('/teacher/timetable'),
  options: () => get<CourseGroup[]>('/admin/timetable/courses'),
  create: (name: string, semester: string) => post<Homeroom>('/admin/homerooms', { name, semester }),
  rename: (id: string, name: string) => put<Homeroom>(adminRoom(id), { name }),
  roster: (id: string) => get<{ class_ids: string[]; students: PersonOption[] }>(`${adminRoom(id)}/roster`),
  saveRoster: (id: string, class_ids: string[], student_ids: string[]) =>
    put<void>(`${adminRoom(id)}/roster`, { class_ids, student_ids }),
  saveLesson: (id: string, weekday: number, period: number, class_id: string, teacher_ids: string[]) =>
    put<void>(slot(id, weekday, period), { class_id, teacher_ids }),
  removeLesson: (id: string, weekday: number, period: number) =>
    del<void>(slot(id, weekday, period)),
}
