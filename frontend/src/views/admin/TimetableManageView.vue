<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { adminApi } from '@/api'
import { timetableApi, type CourseGroup, type Homeroom, type Lesson, type PersonOption } from '@/api/timetable'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import TimetableGrid from '@/components/TimetableGrid.vue'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'

const rooms = ref<Homeroom[]>([])
const options = ref<CourseGroup[]>([])
const roomId = ref('')
const room = computed(() => rooms.value.find(({ id }) => id === roomId.value))
const lessons = ref<Lesson[]>([])
const courseIds = ref<string[]>([])
const studentIds = ref<string[]>([])
const students = ref<PersonOption[]>([])
const loading = ref(true)
const searching = ref(false)
const saving = ref(false)
const error = ref('')
const formError = ref('')
const dialog = ref<'room' | 'roster' | 'lesson' | null>(null)
const rename = ref(false)
const name = ref('')
const semester = ref('')
const courseDraft = ref<string[]>([])
const studentDraft = ref<string[]>([])
const slot = ref({ weekday: 1, period: 1, classId: '', teachers: [] as string[], existing: false })
const semesterCourses = computed(() => options.value.filter((group) => group.semester === room.value?.semester))
const linkedCourses = computed(() => semesterCourses.value.filter(({ id }) => courseIds.value.includes(id)))
const slotTeachers = computed(() => linkedCourses.value.find(({ id }) => id === slot.value.classId)?.teachers ?? [])
let generation = 0
let searchGeneration = 0

function message(err: unknown) {
  const detail = m2ErrorOf(err)
  return detail ? m2ErrorMessage(detail) : err instanceof Error ? err.message : '操作失败'
}

async function load() {
  const request = ++generation
  loading.value = true
  error.value = ''
  try {
    const [list, groups] = await Promise.all([timetableApi.rooms(), timetableApi.options()])
    if (generation !== request) return
    rooms.value = list
    options.value = groups
    if (!list.some(({ id }) => id === roomId.value)) roomId.value = list[0]?.id ?? ''
    if (!roomId.value) return
    const [rows, roster] = await Promise.all([timetableApi.room(roomId.value), timetableApi.roster(roomId.value)])
    if (generation !== request) return
    lessons.value = rows
    courseIds.value = roster.class_ids
    students.value = roster.students
    studentIds.value = roster.students.map(({ id }) => id)
  } catch (err) {
    if (generation === request) error.value = message(err)
  } finally {
    if (generation === request) loading.value = false
  }
}

function openRoom(edit: boolean) {
  rename.value = edit
  name.value = edit ? room.value?.name ?? '' : ''
  semester.value = room.value?.semester ?? ''
  formError.value = ''
  dialog.value = 'room'
}

async function searchStudents(keyword: string) {
  const request = ++searchGeneration
  searching.value = true
  try {
    const data = await adminApi.users({ keyword, role: 'student', size: 30 })
    if (request !== searchGeneration || dialog.value !== 'roster') return
    const selected = students.value.filter(({ id }) => studentDraft.value.includes(id))
    const merged = new Map(selected.map((person) => [person.id, person]))
    for (const person of data.items) {
      merged.set(person.id, { id: person.id, name: `${person.display_name} · ${person.username}` })
    }
    students.value = [...merged.values()]
  } catch (err) {
    if (request === searchGeneration && dialog.value === 'roster') formError.value = message(err)
  } finally {
    if (request === searchGeneration) searching.value = false
  }
}

function openRoster() {
  formError.value = ''
  courseDraft.value = [...courseIds.value]
  studentDraft.value = [...studentIds.value]
  dialog.value = 'roster'
  void searchStudents('')
}

function openLesson(weekday: number, period: number, lesson?: Lesson) {
  formError.value = ''
  const classId = lesson?.class_id ?? linkedCourses.value[0]?.id ?? ''
  slot.value = {
    weekday, period, classId, teachers: lesson?.teachers.map(({ id }) => id) ?? [],
    existing: Boolean(lesson),
  }
  if (!lesson) selectDefaultTeacher()
  dialog.value = 'lesson'
}

function selectDefaultTeacher() {
  slot.value.teachers = slotTeachers.value.length === 1 ? [slotTeachers.value[0].id] : []
}

async function save(remove = false) {
  saving.value = true
  formError.value = ''
  try {
    if (dialog.value === 'room') {
      const saved = rename.value
        ? await timetableApi.rename(roomId.value, name.value.trim())
        : await timetableApi.create(name.value.trim(), semester.value.trim())
      roomId.value = saved.id
    } else if (dialog.value === 'roster') {
      await timetableApi.saveRoster(roomId.value, courseDraft.value, studentDraft.value)
    } else if (dialog.value === 'lesson') {
      const { weekday, period, classId, teachers } = slot.value
      if (remove) await timetableApi.removeLesson(roomId.value, weekday, period)
      else await timetableApi.saveLesson(roomId.value, weekday, period, classId, teachers)
    }
    dialog.value = null
    ElMessage.success(remove ? '已移除本节课' : '已保存')
    await load()
  } catch (err) {
    formError.value = message(err)
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="课表管理">
      <template #actions>
        <el-button type="primary" @click="openRoom(false)">新建行政班</el-button>
      </template>
    </PageHeader>
    <div v-if="rooms.length" class="room-toolbar">
      <el-select v-model="roomId" aria-label="行政班" @change="load">
        <el-option v-for="item in rooms" :key="item.id" :value="item.id" :label="`${item.name} · ${item.semester}`" />
      </el-select>
      <el-button :disabled="loading" @click="openRoom(true)">修改班名</el-button>
      <el-button :disabled="loading" @click="openRoster">课程班与学生</el-button>
    </div>
    <AsyncState :loading="loading" :error="error" :empty="!rooms.length" empty-text="请先新建行政班" @retry="load">
      <el-alert v-if="!courseIds.length" title="请先关联课程班，再点击表格节次排课" type="info" :closable="false" />
      <TimetableGrid :lessons="lessons" :editable="Boolean(courseIds.length)" @select="openLesson" />
    </AsyncState>

    <el-dialog
      :model-value="dialog !== null"
      :title="dialog === 'room' ? (rename ? '修改班名' : '新建行政班') : dialog === 'roster' ? '课程班与学生' : `周${'一二三四五'[slot.weekday - 1]}第 ${slot.period} 节`"
      width="min(600px, 92vw)"
      :close-on-click-modal="false"
      @close="dialog = null"
    >
      <el-alert v-if="formError" :title="formError" type="error" :closable="false" class="dialog-error" />
      <el-form label-position="top">
        <template v-if="dialog === 'room'">
          <el-form-item label="行政班名称"><el-input v-model="name" maxlength="80" /></el-form-item>
          <el-form-item v-if="!rename" label="学期">
            <el-select v-model="semester" filterable allow-create default-first-option>
              <el-option v-for="term in [...new Set(options.map((group) => group.semester))]" :key="term" :value="term" />
            </el-select>
          </el-form-item>
        </template>
        <template v-else-if="dialog === 'roster'">
          <el-form-item label="课程班">
            <el-select v-model="courseDraft" multiple filterable placeholder="选择同学期各科课程班">
              <el-option v-for="group in semesterCourses" :key="group.id" :value="group.id" :label="`${group.course_name} · ${group.name}`" />
            </el-select>
          </el-form-item>
          <el-form-item label="学生">
            <el-select v-model="studentDraft" multiple filterable remote :remote-method="searchStudents" :loading="searching" placeholder="按姓名或账号搜索">
              <el-option v-for="person in students" :key="person.id" :value="person.id" :label="person.name" />
            </el-select>
          </el-form-item>
        </template>
        <template v-else-if="dialog === 'lesson'">
          <el-form-item label="课程班">
            <el-select v-model="slot.classId" @change="selectDefaultTeacher">
              <el-option v-for="group in linkedCourses" :key="group.id" :value="group.id" :label="`${group.course_name} · ${group.name}`" />
            </el-select>
          </el-form-item>
          <el-form-item label="本节授课老师">
            <el-select v-model="slot.teachers" multiple placeholder="可安排多位老师共同授课">
              <el-option v-for="person in slotTeachers" :key="person.id" :value="person.id" :label="person.name" />
            </el-select>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button v-if="dialog === 'lesson' && slot.existing" type="danger" plain :disabled="saving" @click="save(true)">移除本节课</el-button>
        <el-button :disabled="saving" @click="dialog = null">取消</el-button>
        <el-button
          type="primary"
          :loading="saving"
          :disabled="dialog === 'room' ? !name.trim() || (!rename && !semester.trim()) : dialog === 'lesson' && !slot.teachers.length"
          @click="save()"
        >保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.room-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 16px; }
.room-toolbar .el-select { width: min(300px, 100%); }
.el-form .el-select { width: 100%; }
.el-alert { margin-bottom: 12px; }
</style>
