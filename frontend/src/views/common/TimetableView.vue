<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { timetableApi, type Homeroom, type Lesson } from '@/api/timetable'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import TimetableGrid from '@/components/TimetableGrid.vue'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'

const route = useRoute()
const teacher = computed(() => route.name === 'teacher-timetable')
const loading = ref(true)
const error = ref('')
const rooms = ref<Homeroom[]>([])
const lessons = ref<Lesson[]>([])
const roomId = ref('')
const semester = ref('')
const semesters = computed(() => [...new Set(lessons.value.map((lesson) => lesson.semester))])
const visible = computed(() => teacher.value
  ? lessons.value.filter((lesson) => lesson.semester === semester.value)
  : lessons.value)
let generation = 0

async function load() {
  const request = ++generation
  loading.value = true
  error.value = ''
  try {
    if (teacher.value) {
      const rows = await timetableApi.teacher()
      if (request !== generation) return
      lessons.value = rows
      if (!semesters.value.includes(semester.value)) semester.value = semesters.value[0] ?? ''
    } else {
      const list = await timetableApi.rooms()
      if (request !== generation) return
      rooms.value = list
      if (!list.some((room) => room.id === roomId.value)) roomId.value = list[0]?.id ?? ''
      const rows = roomId.value ? await timetableApi.room(roomId.value) : []
      if (request === generation) lessons.value = rows
    }
  } catch (err) {
    if (request !== generation) return
    const detail = m2ErrorOf(err)
    error.value = detail ? m2ErrorMessage(detail) : '课表加载失败'
  } finally {
    if (request === generation) loading.value = false
  }
}

onMounted(load)
watch(teacher, () => { lessons.value = []; void load() })
</script>

<template>
  <div class="kt-page">
    <PageHeader :title="teacher ? '教师课表' : '班级课表'" />
    <div v-if="teacher ? semesters.length : rooms.length" class="schedule-filter">
      <el-select v-if="teacher" v-model="semester" aria-label="学期">
        <el-option v-for="term in semesters" :key="term" :value="term" :label="term" />
      </el-select>
      <el-select v-else v-model="roomId" aria-label="行政班" @change="load">
        <el-option v-for="room in rooms" :key="room.id" :value="room.id" :label="`${room.name} · ${room.semester}`" />
      </el-select>
    </div>
    <AsyncState :loading="loading" :error="error" @retry="load">
      <el-empty v-if="!teacher && !rooms.length" description="暂无可查看的行政班" />
      <template v-else>
        <el-alert v-if="!visible.length" title="暂无已排课程" type="info" :closable="false" class="schedule-filter" />
        <TimetableGrid :lessons="visible" :show-class="teacher" />
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.schedule-filter { margin-bottom: 16px; }
.schedule-filter .el-select { width: min(320px, 100%); }
</style>
