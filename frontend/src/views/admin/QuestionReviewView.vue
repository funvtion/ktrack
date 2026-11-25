<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  courseApi,
  questionRequestApi,
  type Course,
  type QuestionRequestSummary,
} from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const courses = ref<Course[]>([])
const courseId = ref('')
const status = ref('pending')
const rows = ref<QuestionRequestSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const error = ref('')

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<Record<string, unknown> | null>(null)

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

function typeLabel(type: string): string {
  return (
    {
      create: '新增题目',
      update: '修改题目',
      delete: '删除题目',
      set_status: '发布/停用',
      import_batch: 'CSV 批量导入',
    }[type] ?? type
  )
}

async function load(): Promise<void> {
  if (!courseId.value) return
  loading.value = true
  error.value = ''
  try {
    const result = await questionRequestApi.list({
      course_id: courseId.value,
      status: status.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '审核列表加载失败'
  } finally {
    loading.value = false
  }
}

async function openDetail(row: QuestionRequestSummary): Promise<void> {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = (await questionRequestApi.detail(row.id)) as unknown as Record<string, unknown>
  } catch (err) {
    showError(err, '申请详情加载失败')
  } finally {
    detailLoading.value = false
  }
}

async function approve(row: QuestionRequestSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(`批准申请 ${row.id.slice(0, 8)}？批准后正式题/版本立即生效。`, '批准申请', {
      type: 'warning',
      confirmButtonText: '批准',
    })
  } catch {
    return
  }
  try {
    const result = await questionRequestApi.approve(row.id)
    ElMessage.success(`已批准，题目 ${result.result_question_id ?? ''}`)
    detailVisible.value = false
    await load()
  } catch (err) {
    showError(err, '批准失败')
  }
}

async function reject(row: QuestionRequestSummary): Promise<void> {
  let reason = ''
  try {
    const result = await ElMessageBox.prompt('请输入驳回原因（会记录到申请与审计）', '驳回申请', {
      inputType: 'textarea',
      inputValidator: (value) => Boolean(value.trim()) || '驳回原因必填',
      confirmButtonText: '驳回',
    })
    reason = result.value
  } catch {
    return
  }
  try {
    await questionRequestApi.reject(row.id, reason.trim())
    ElMessage.success('已驳回')
    detailVisible.value = false
    await load()
  } catch (err) {
    showError(err, '驳回失败')
  }
}

async function loadCourses(): Promise<void> {
  try {
    const data = await courseApi.list({ page: 1, page_size: 100 })
    courses.value = data.items
    courseId.value = data.items[0]?.id ?? ''
  } catch (err) {
    showError(err, '课程加载失败')
  }
}

onMounted(async () => {
  await loadCourses()
  await load()
})
</script>

<template>
  <div class="kt-page">
    <PageHeader title="题目审核" subtitle="管理员审核教师提交的新增/修改/删除/发布停用/批量导入申请；批准写正式题、版本与审计，驳回必须填写原因。" />

    <div class="toolbar">
      <el-select v-model="courseId" class="toolbar__course" filterable @change="() => { page = 1; load() }">
        <el-option v-for="course in courses" :key="course.id" :label="`${course.code} · ${course.name}`" :value="course.id" />
      </el-select>
      <el-select v-model="status" class="toolbar__status" @change="() => { page = 1; load() }">
        <el-option label="待审核" value="pending" />
        <el-option label="全部" value="" />
        <el-option label="已通过" value="approved" />
        <el-option label="已驳回" value="rejected" />
        <el-option label="已撤回" value="withdrawn" />
      </el-select>
      <el-button @click="load">刷新</el-button>
      <span class="kt-muted toolbar__count">共 {{ total }} 条</span>
    </div>

    <AsyncState :loading="loading" :error="error" :empty="!rows.length && !loading" empty-text="没有待审核申请" @retry="load">
      <el-table :data="rows" stripe>
        <el-table-column label="类型" width="130">
          <template #default="{ row }">{{ typeLabel(row.request_type) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }"><el-tag size="small">{{ row.status }}</el-tag></template>
        </el-table-column>
        <el-table-column label="申请 ID" min-width="200">
          <template #default="{ row }"><span class="kt-mono">{{ row.id }}</span></template>
        </el-table-column>
        <el-table-column label="基准" width="150">
          <template #default="{ row }">
            <span v-if="row.base_version_no">v{{ row.base_version_no }}</span>
            <span v-else-if="row.base_content_hash" class="kt-mono">{{ row.base_content_hash.slice(0, 10) }}…</span>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="提交时间" width="180">
          <template #default="{ row }">{{ row.created_at }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" @click="openDetail(row)">详情</el-button>
            <el-button v-if="row.status === 'pending'" text type="success" @click="approve(row)">批准</el-button>
            <el-button v-if="row.status === 'pending'" text type="danger" @click="reject(row)">驳回</el-button>
          </template>
        </el-table-column>
      </el-table>
    </AsyncState>

    <div v-if="total > pageSize" class="pager">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="load" />
    </div>

    <el-drawer v-model="detailVisible" title="申请详情" size="600px">
      <div v-loading="detailLoading">
        <pre v-if="detail" class="json">{{ JSON.stringify(detail, null, 2) }}</pre>
      </div>
      <template #footer>
        <el-button @click="detailVisible = false">关闭</el-button>
      </template>
    </el-drawer>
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
  width: 260px;
}
.toolbar__status {
  width: 140px;
}
.toolbar__count {
  margin-left: auto;
  font-size: 12.5px;
}
.json {
  margin: 0;
  padding: 12px;
  background: #f7f9fd;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.pager {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
</style>
