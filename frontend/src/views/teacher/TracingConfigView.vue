<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  courseApi,
  isMockMode,
  tracingApi,
  type Course,
  type CourseTracingConfig,
  type TracingReplay,
} from '@/api'
import { useSessionStore } from '@/stores/session'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const session = useSessionStore()
const isAdmin = computed(() => session.hasRole('admin'))

const courses = ref<Pick<Course, 'id' | 'code' | 'name'>[]>([])
const courseId = ref('')
const loading = ref(true)
const error = ref('')
const config = ref<CourseTracingConfig | null>(null)
const saving = ref(false)
const form = reactive({
  p_init: 0.3,
  p_learn: 0.2,
  p_guess: 0.2,
  p_slip: 0.1,
  p_forget: 0,
})

const studentId = ref('')
const replayLoading = ref(false)
const replay = ref<TracingReplay | null>(null)
const rebuilding = ref(false)

function errorMessage(err: unknown, fallback: string): string {
  const m2 = m2ErrorOf(err)
  return m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback
}

async function loadPage(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    courses.value = isAdmin.value || isMockMode
      ? (await courseApi.list({ page: 1, page_size: 100 })).items
      : (await courseApi.teaching()).map(({ course_id, code, name }) => ({ id: course_id, code, name }))
    if (!courses.value.some((course) => course.id === courseId.value)) {
      courseId.value = courses.value[0]?.id ?? ''
      replay.value = null
      studentId.value = ''
    }
    await loadConfig()
  } catch (err) {
    error.value = errorMessage(err, '课程加载失败')
  } finally {
    loading.value = false
  }
}

async function loadConfig(): Promise<void> {
  config.value = null
  if (!courseId.value) return
  loading.value = true
  error.value = ''
  try {
    config.value = await tracingApi.config(courseId.value)
    Object.assign(form, config.value.params)
  } catch (err) {
    error.value = errorMessage(err, '追踪参数加载失败')
  } finally {
    loading.value = false
  }
}

async function changeCourse(): Promise<void> {
  replay.value = null
  studentId.value = ''
  await loadConfig()
}

async function saveConfig(): Promise<void> {
  if (!config.value) return
  saving.value = true
  try {
    config.value = await tracingApi.updateConfig(courseId.value, {
      params: { ...form },
      expected_version: config.value.version,
    })
    Object.assign(form, config.value.params)
    ElMessage.success('参数已保存，仅影响之后的作答')
  } catch (err) {
    ElMessage.error(errorMessage(err, '参数保存失败'))
  } finally {
    saving.value = false
  }
}

async function runReplay(): Promise<void> {
  if (!courseId.value || !studentId.value.trim()) {
    ElMessage.warning('请选择课程并输入学生 ID')
    return
  }
  replayLoading.value = true
  replay.value = null
  try {
    replay.value = await tracingApi.replay(studentId.value.trim(), courseId.value)
  } catch (err) {
    ElMessage.error(errorMessage(err, '重放加载失败'))
  } finally {
    replayLoading.value = false
  }
}

async function rebuild(): Promise<void> {
  if (!isAdmin.value || !courseId.value || !studentId.value.trim()) {
    ElMessage.warning('仅管理员可按学生重建')
    return
  }
  rebuilding.value = true
  try {
    const result = await tracingApi.rebuild({
      course_id: courseId.value,
      student_id: studentId.value.trim(),
    })
    ElMessage.success(`重建完成：${result.event_count} 个事件`)
  } catch (err) {
    ElMessage.error(errorMessage(err, '重建失败'))
  } finally {
    rebuilding.value = false
  }
}

onMounted(loadPage)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="知识追踪参数与重放" subtitle="课程级 BKT 参数只影响之后的新作答；历史重放使用原参数与事件顺序，管理员可重建派生快照。" />

    <div class="toolbar">
      <el-select
        v-model="courseId"
        class="toolbar__course"
        aria-label="课程"
        placeholder="选择课程"
        :disabled="loading || saving || replayLoading || rebuilding"
        filterable
        @change="changeCourse"
      >
        <el-option v-for="course in courses" :key="course.id" :label="`${course.code} · ${course.name}`" :value="course.id" />
      </el-select>
      <el-button :disabled="loading || saving || replayLoading || rebuilding" @click="loadPage">刷新参数</el-button>
    </div>

    <AsyncState
      :loading="loading"
      :error="error"
      :empty="!courses.length"
      :empty-text="isAdmin ? '暂无课程' : '暂无授课课程'"
      @retry="loadPage"
    >
      <template v-if="config">
        <div class="kt-card kt-card--pad">
          <div class="kt-section-title">BKT 参数（版本 v{{ config.version }}，生效于 {{ config.effective_at }}）</div>
          <el-form label-width="120px" class="params">
            <el-form-item label="p_init"><el-input-number v-model="form.p_init" :min="0" :max="1" :step="0.01" /></el-form-item>
            <el-form-item label="p_learn"><el-input-number v-model="form.p_learn" :min="0" :max="1" :step="0.01" /></el-form-item>
            <el-form-item label="p_guess"><el-input-number v-model="form.p_guess" :min="0" :max="1" :step="0.01" /></el-form-item>
            <el-form-item label="p_slip"><el-input-number v-model="form.p_slip" :min="0" :max="1" :step="0.01" /></el-form-item>
            <el-form-item label="p_forget"><el-input-number v-model="form.p_forget" :min="0" :max="1" :step="0.01" /></el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="saving" @click="saveConfig">保存新参数版本</el-button>
            </el-form-item>
          </el-form>
        </div>
      </template>
    </AsyncState>

    <div v-if="courseId && !loading && !error" class="kt-card kt-card--pad replay-card">
      <div class="kt-section-title">学生重放 / 重建</div>
      <div class="replay-toolbar">
        <el-input v-model="studentId" placeholder="学生 UUID" class="kt-mono replay-toolbar__student" />
        <el-button :loading="replayLoading" @click="runReplay">加载重放</el-button>
        <el-button v-if="isAdmin" type="warning" :loading="rebuilding" @click="rebuild">重建派生快照</el-button>
      </div>
      <p class="kt-muted hint">重放只读展示；重建仅管理员，重复重建应逐值一致，不修改原始答案/成绩。</p>

      <template v-if="replay">
        <div v-for="item in replay.items" :key="item.knowledge_point_id" class="replay-item">
          <div class="replay-item__title kt-mono">{{ item.knowledge_point_id }}</div>
          <el-table :data="item.events" size="small" stripe>
            <el-table-column prop="position" label="题序" width="70" />
            <el-table-column prop="correct" label="正确" width="80">
              <template #default="{ row }">{{ row.correct ? '是' : '否' }}</template>
            </el-table-column>
            <el-table-column prop="mastery" label="掌握度" width="130" />
            <el-table-column prop="parameter_version_id" label="参数版本" min-width="180" />
            <el-table-column prop="algorithm_version" label="算法" width="100" />
          </el-table>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 14px;
}
.toolbar__course {
  width: 280px;
}
.params {
  max-width: 420px;
}
.replay-card {
  margin-top: 16px;
}
.replay-toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
}
.replay-toolbar__student {
  width: 360px;
}
.hint {
  margin: 8px 0 0;
  font-size: 11.5px;
}
.replay-item {
  margin-top: 14px;
}
.replay-item__title {
  font-size: 11.5px;
  color: var(--kt-text-muted);
  margin-bottom: 6px;
}
</style>
