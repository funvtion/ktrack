<script setup lang="ts">
import { computed } from 'vue'
import type { Lesson } from '@/api/timetable'

const props = defineProps<{ lessons: Lesson[]; showClass?: boolean; editable?: boolean }>()
const emit = defineEmits<{ select: [weekday: number, period: number, lesson?: Lesson] }>()
const days = ['周一', '周二', '周三', '周四', '周五']
const rows = computed(() => {
  const slots = new Map(props.lessons.map((lesson) => [`${lesson.weekday}:${lesson.period}`, lesson]))
  return Array.from({ length: 5 }, (_, index) => {
    const period = index + 1
    return {
      period,
      cells: days.map((day, index) => ({
        day, weekday: index + 1, lesson: slots.get(`${index + 1}:${period}`),
      })),
    }
  })
})
</script>

<template>
  <div class="schedule-scroll kt-card">
    <table class="schedule" aria-label="每周课程表">
      <thead>
        <tr>
          <th scope="col">节次</th>
          <th v-for="day in days" :key="day" scope="col">{{ day }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="{ period, cells } in rows" :key="period">
          <th scope="row">第 {{ period }} 节</th>
          <td v-for="{ day, weekday, lesson } in cells" :key="day">
            <component
              :is="editable ? 'button' : 'div'"
              :class="['slot', { 'slot--scheduled': lesson, 'slot--editable': editable }]"
              :aria-label="editable ? `${day}第${period}节，${lesson?.course_name ?? '添加课程'}` : undefined"
              @click="editable && emit('select', weekday, period, lesson)"
            >
              <template v-if="lesson">
                <strong>{{ lesson.course_name }}</strong>
                <span>{{ showClass ? lesson.homeroom_name : (lesson.teachers.map(({ name }) => name).join('、') || '待安排老师') }}</span>
              </template>
              <span v-else-if="editable" class="add">＋</span>
            </component>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.schedule-scroll { overflow-x: auto; padding: 6px; }
.schedule { width: 100%; min-width: 640px; table-layout: fixed; border-collapse: collapse; }
.schedule tr { border-bottom: 1px solid #e9eef6; }
.schedule tr:last-child { border-bottom: 0; }
.schedule thead { background: #f5f7fb; }
.schedule th { color: #516380; padding: 12px 5px; font-size: 13px; text-align: center; }
.schedule th:first-child { width: 74px; }
.schedule td { padding: 5px; vertical-align: top; border-left: 1px solid #e9eef6; }
.slot {
  display: flex;
  width: 100%;
  min-height: 67px;
  padding: 8px 10px;
  box-sizing: border-box;
  flex-direction: column;
  justify-content: center;
  text-align: left;
  gap: 4px;
  color: #41597e;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 8px;
  font: inherit;
  font-size: 12px;
}
.slot strong { font-size: 14px; color: #213c73; }
.slot--scheduled { background: #edf3ff; border-left: 3px solid #5880cf; }
.slot--editable { cursor: pointer; }
.slot--editable:hover, .slot--editable:focus-visible { border-color: #5880cf; }
.add { align-self: center; color: #5880cf; font-size: 18px; }
</style>
