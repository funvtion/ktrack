<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import {
  courseApi,
  publicationApi,
  type Course,
  type PublicationDetail,
  type PublicationResultRow,
  type PublicationSummary,
} from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import { ElMessage, ElMessageBox } from 'element-plus'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const courses = ref<Course[]>([])
const courseId = ref('')
const rows = ref<PublicationSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const error = ref('')

const detailVisible = ref(false)
const detail = ref<PublicationDetail | null>(null)
const resultClassId = ref('')
const results = ref<PublicationResultRow[]>([])
const resultsLoading = ref(false)
const ending = ref(false)

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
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

async function load(): Promise<void> {
  if (!courseId.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await publicationApi.list({
      course_id: courseId.value,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = data.items
    total.value = data.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '发布列表加载失败'
  } finally {
    loading.value = false
  }
}

async function openDetail(row: PublicationSummary): Promise<void> {
  detailVisible.value = true
  detail.value = null
  results.value = []
  try {
    detail.value = await publicationApi.detail(row.id)
    resultClassId.value = detail.value.targets[0]?.class_id ?? ''
    if (resultClassId.value) await loadResults()
  } catch (err) {
    showError(err, '发布详情加载失败')
  }
}

async function loadResults(): Promise<void> {
  if (!detail.value || !resultClassId.value) return
  resultsLoading.value = true
  try {
    const data = await publicationApi.results(detail.value.id, resultClassId.value, 1, 100)
    results.value = data.items
  } catch (err) {
    results.value = []
    showError(err, '成绩加载失败')
  } finally {
    resultsLoading.value = false
  }
}

async function endPractice(): Promise<void> {
  const publication = detail.value
  if (!publication?.can_end || publication.ended_at || ending.value) return
  try {
    await ElMessageBox.confirm(
      '结束后，所有目标班的学生将不能再提交这份试卷，已提交的成绩可以继续查看。',
      '结束正式作答',
      { type: 'warning', confirmButtonText: '结束作答', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  ending.value = true
  try {
    const { ended_at } = await publicationApi.end(publication.id)
    if (detail.value?.id === publication.id) {
      detail.value = { ...detail.value, ended_at, can_end: false }
    }
    ElMessage.success('已结束正式作答')
    await load()
  } catch (err) {
    showError(err, '结束作答失败')
  } finally {
    ending.value = false
  }
}

watch(courseId, () => {
  page.value = 1
  void load()
})

onMounted(async () => {
  await loadCourses()
  await load()
})
</script>

<template>
  <div class="kt-page">
    <PageHeader title="已发布试卷" subtitle="查看课程内不可变发布版本、目标班与成绩；发布后不可撤回、不可追加目标班，学生多班只对应同一版本。" />

    <div class="toolbar">
      <el-select v-model="courseId" class="toolbar__course" filterable>
        <el-option v-for="course in courses" :key="course.id" :label="`${course.code} · ${course.name}`" :value="course.id" />
      </el-select>
      <el-button @click="load">刷新</el-button>
      <span class="kt-muted toolbar__count">共 {{ total }} 份</span>
    </div>

    <AsyncState :loading="loading" :error="error" :empty="!rows.length && !loading" empty-text="还没有已发布试卷" @retry="load">
      <el-table :data="rows" stripe>
        <el-table-column prop="title" label="标题" min-width="240" />
        <el-table-column label="版本" width="90">
          <template #default="{ row }">v{{ row.version_no }}</template>
        </el-table-column>
        <el-table-column prop="question_count" label="题数" width="80" />
        <el-table-column prop="total_score" label="总分" width="100" />
        <el-table-column prop="target_count" label="目标班" width="90" />
        <el-table-column prop="published_at" label="发布时间" width="180" />
        <el-table-column label="作答状态" width="105">
          <template #default="{ row }">{{ row.ended_at ? '已结束' : '开放' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }"><el-button text type="primary" @click="openDetail(row)">详情</el-button></template>
        </el-table-column>
      </el-table>
    </AsyncState>

    <div v-if="total > pageSize" class="pager">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="load" />
    </div>

    <el-drawer v-model="detailVisible" title="发布详情" size="780px">
      <template v-if="detail">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="标题">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="版本">v{{ detail.version_no }}</el-descriptions-item>
          <el-descriptions-item label="发布人">{{ detail.publisher.display_name }}</el-descriptions-item>
          <el-descriptions-item label="发布时间">{{ detail.published_at }}</el-descriptions-item>
          <el-descriptions-item label="总分">{{ detail.total_score }}</el-descriptions-item>
          <el-descriptions-item label="判分版本">{{ detail.grading_version }}</el-descriptions-item>
          <el-descriptions-item label="正式作答" :span="2">
            <span v-if="detail.ended_at">已结束</span>
            <el-button v-else-if="detail.can_end" type="warning" plain size="small" :loading="ending" @click="endPractice">结束作答</el-button>
            <span v-else>开放</span>
          </el-descriptions-item>
          <el-descriptions-item label="目标班" :span="2">
            <el-tag v-for="target in detail.targets" :key="target.class_id" size="small" class="target-tag">{{ target.class_name }}</el-tag>
          </el-descriptions-item>
        </el-descriptions>

        <div class="section-title">题目快照</div>
        <el-table :data="detail.items" stripe>
          <el-table-column prop="position" label="#" width="50" />
          <el-table-column prop="stem" label="题干" min-width="320" show-overflow-tooltip />
          <el-table-column prop="question_type" label="题型" width="110" />
          <el-table-column prop="difficulty" label="难度" width="80" />
          <el-table-column prop="score" label="分值" width="90" />
          <el-table-column label="标准答案" width="180">
            <template #default="{ row }">{{ JSON.stringify(row.correct_answer) }}</template>
          </el-table-column>
        </el-table>

        <div class="section-title">目标班成绩</div>
        <div class="result-toolbar">
          <el-select v-model="resultClassId" class="result-toolbar__class" @change="loadResults">
            <el-option v-for="target in detail.targets" :key="target.class_id" :label="target.class_name" :value="target.class_id" />
          </el-select>
          <el-button :loading="resultsLoading" @click="loadResults">刷新</el-button>
        </div>
        <el-table v-loading="resultsLoading" :data="results" stripe>
          <el-table-column prop="display_name" label="学生" min-width="140" />
          <el-table-column prop="total_score" label="成绩" width="100" />
          <el-table-column prop="submitted_at" label="提交时间" width="180" />
          <el-table-column label="状态" width="100">
            <template #default="{ row }">{{ row.attempt_id ? '已提交' : '未提交' }}</template>
          </el-table-column>
        </el-table>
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
.toolbar__count {
  margin-left: auto;
  font-size: 12.5px;
}
.section-title {
  margin: 18px 0 8px;
  font-size: 13px;
  font-weight: 600;
}
.target-tag {
  margin-right: 6px;
}
.result-toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}
.result-toolbar__class {
  width: 220px;
}
.pager {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
</style>
