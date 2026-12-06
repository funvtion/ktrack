<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  officialAttemptApi,
  studentPublicationApi,
  type StudentPublicationSummary,
} from '@/api'
import { useSessionStore } from '@/stores/session'
import { findAttemptByPublication } from '@/utils/attemptLookup'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const session = useSessionStore()
const route = useRoute()
const router = useRouter()
const loading = ref(false)
const error = ref('')
const rows = ref<StudentPublicationSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const resultPublicationId = ref<string | null>(null)
let listRequest: AbortController | null = null
let resultGeneration = 0

const pendingCount = computed(() => rows.value.filter((row) => row.can_submit && !row.submitted).length)
const courseId = computed(() => typeof route.query.course_id === 'string' ? route.query.course_id : undefined)

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

async function load(): Promise<void> {
  listRequest?.abort()
  if (!session.user?.id) {
    listRequest = null
    loading.value = false
    return
  }
  const request = new AbortController()
  listRequest = request
  loading.value = true
  error.value = ''
  try {
    const data = await studentPublicationApi.list(page.value, pageSize.value, request.signal, courseId.value)
    if (request !== listRequest) return
    rows.value = data.items
    total.value = data.total
  } catch (err) {
    if (request !== listRequest) return
    error.value = err instanceof Error ? err.message : '发布试卷加载失败'
  } finally {
    if (request === listRequest) {
      listRequest = null
      loading.value = false
    }
  }
}

function start(row: StudentPublicationSummary): void {
  void router.push(`/student/publications/${row.publication_id}/attempt`)
}

async function openResult(row: StudentPublicationSummary): Promise<void> {
  const userId = session.user?.id
  if (!userId) return
  const generation = ++resultGeneration
  resultPublicationId.value = row.publication_id
  try {
    const attempt = await findAttemptByPublication(
      (pageNumber, pageSizeNumber) => officialAttemptApi.history(userId, pageNumber, pageSizeNumber),
      row.publication_id,
      () => generation === resultGeneration && session.user?.id === userId,
    )
    if (generation !== resultGeneration || session.user?.id !== userId) return
    if (!attempt) {
      ElMessage.info('已分页查询全部正式历史，未找到该发布版本的成绩')
      return
    }
    void router.push(`/student/official-result/${attempt.attempt_id}`)
  } catch (err) {
    if (generation !== resultGeneration || session.user?.id !== userId) return
    showError(err, '成绩查询失败')
  } finally {
    if (generation === resultGeneration) resultPublicationId.value = null
  }
}

watch([() => session.user?.id, courseId], () => {
  resultGeneration += 1
  resultPublicationId.value = null
  rows.value = []
  total.value = 0
  page.value = 1
  error.value = ''
  void load()
}, { immediate: true, flush: 'sync' })

onBeforeUnmount(() => {
  listRequest?.abort()
  listRequest = null
  resultGeneration += 1
})
</script>

<template>
  <div class="kt-page">
    <PageHeader title="正式作答" :subtitle="courseId ? '当前显示所选课程的已发布试卷。打开正式试卷后将暂停学习助手。' : '打开正式试卷后暂停使用学习助手，交卷或作答正式结束后恢复。'">
      <template v-if="courseId" #actions>
        <el-button @click="router.push({ name: 'student-publications' })">查看全部试卷</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" :empty="!rows.length && !loading" :empty-text="courseId ? '这门课程暂无向你所在班级发布的试卷' : '当前没有可作答的发布试卷'" @retry="load">
      <el-alert
        v-if="pendingCount"
        class="banner"
        type="info"
        :closable="false"
        show-icon
        :title="`你有 ${pendingCount} 份未提交的正式试卷；每份只有一次提交机会。`"
      />
      <div class="grid">
        <article v-for="row in rows" :key="row.publication_id" class="card kt-card">
          <div class="card__head">
            <span class="card__version">v{{ row.version_no }}</span>
            <el-tag v-if="row.submitted" size="small" type="success">已提交</el-tag>
            <el-tag v-else-if="row.ended_at" size="small" type="info">已结束</el-tag>
            <el-tag v-else-if="row.can_submit" size="small" type="warning">待作答</el-tag>
            <el-tag v-else size="small" type="info">不可作答</el-tag>
          </div>
          <h3 class="card__title">{{ row.title }}</h3>
          <p class="kt-muted card__meta">{{ row.question_count }} 题 · 满分 {{ row.total_score }} · 发布于 {{ row.published_at }}</p>
          <div class="card__actions">
            <el-button v-if="row.submitted" type="primary" link :loading="resultPublicationId === row.publication_id" @click="openResult(row)">查看成绩</el-button>
            <el-button v-else-if="row.can_submit" type="primary" @click="start(row)">开始正式作答</el-button>
            <span v-else-if="row.ended_at" class="kt-muted">本次作答已结束</span>
            <span v-else class="kt-muted">已不在目标班级，不能提交</span>
          </div>
        </article>
      </div>
    </AsyncState>

    <div v-if="total > pageSize" class="pager">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="load" />
    </div>
  </div>
</template>

<style scoped>
.banner {
  margin-bottom: 14px;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 14px;
}
.card {
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.card__version {
  font-size: 11.5px;
  color: var(--kt-primary);
  background: #eef3ff;
  border-radius: 6px;
  padding: 2px 7px;
}
.card__title {
  margin: 4px 0 0;
  font-size: 16px;
}
.card__meta {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
}
.card__actions {
  margin-top: 6px;
}
.pager {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
</style>
