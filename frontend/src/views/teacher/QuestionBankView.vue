<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { EChartsOption } from 'echarts'
import {
  courseApi,
  isMockMode,
  questionApi,
  type Course,
  type KnowledgeNode,
  type Question,
  type QuestionStats,
} from '@/api'
import { formatDate, questionTypeOptions } from '@/utils/format'
import { useSessionStore } from '@/stores/session'
import AsyncState from '@/components/AsyncState.vue'
import EChart from '@/components/EChart.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionCsvImportDialog from '@/components/QuestionCsvImportDialog.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const isAdmin = computed(() => session.hasRole('admin'))

const loading = ref(true)
const error = ref('')
const rows = ref<Question[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(10)

const courses = ref<Course[]>([])
const teachingCourseIds = ref(new Set<string>())
const tree = ref<KnowledgeNode[]>([])
const stats = ref<QuestionStats | null>(null)

const filters = reactive({
  course_id: String(route.query.course_id ?? ''),
  knowledge_id: '',
  difficulty: '',
  question_type: '',
  status: '',
  keyword: '',
})

const knowledgeOptions = computed(() => {
  const rowsData: { id: string; label: string }[] = []
  const walk = (nodes: KnowledgeNode[], depth: number): void => {
    nodes.forEach((node) => {
      rowsData.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
      walk(node.children, depth + 1)
    })
  }
  walk(tree.value, 0)
  return rowsData
})

const importVisible = ref(false)
const canRequestSelectedCourse = computed(() => canRequestCourse(filters.course_id))

const statOption = computed<EChartsOption>(() => {
  const byDifficulty = stats.value?.by_difficulty ?? {}
  const levels = ['1', '2', '3', '4', '5']
  return {
    title: {
      text: `难度分布${stats.value ? `（${stats.value.knowledge_point_name}）` : ''}`,
      left: 0,
      textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' },
    },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (value) => `${value} 道` },
    grid: { left: 40, right: 16, top: 44, bottom: 26 },
    xAxis: {
      type: 'category',
      data: levels.map((level) => `难度 ${level}`),
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisLabel: { color: '#8a94a6', fontSize: 11 },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      name: '题量',
      nameTextStyle: { color: '#8a94a6', fontSize: 11 },
      axisLabel: { color: '#8a94a6', fontSize: 11 },
      splitLine: { lineStyle: { color: '#eef1f7' } },
    },
    series: [
      {
        name: '题量',
        type: 'bar',
        barWidth: 26,
        data: levels.map((level) => byDifficulty[level] ?? 0),
        itemStyle: {
          borderRadius: [6, 6, 0, 0],
          color: '#2f6bff',
        },
      },
    ],
  }
})

async function loadCourses(): Promise<void> {
  const [result, teaching] = await Promise.all([
    courseApi.list({ page: 1, page_size: 50 }),
    isAdmin.value || isMockMode ? [] : courseApi.teaching(),
  ])
  courses.value = result.items
  teachingCourseIds.value = new Set(teaching.map((course) => course.course_id))
  if (!filters.course_id) {
    filters.course_id = (isAdmin.value ? result.items[0] : result.items.find((course) => canRequestCourse(course.id)))?.id
      ?? result.items[0]?.id ?? ''
  }
}

async function loadTree(): Promise<void> {
  if (!filters.course_id) {
    tree.value = []
    return
  }
  tree.value = (await courseApi.tree(filters.course_id)).nodes
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await questionApi.list({
      page: page.value,
      page_size: size.value,
      course_id: filters.course_id || undefined,
      knowledge_point_id: filters.knowledge_id || undefined,
      difficulty: filters.difficulty ? Number(filters.difficulty) : undefined,
      question_type: filters.question_type || undefined,
      status: filters.status || undefined,
      code: filters.keyword.trim() || undefined,
    })
    rows.value = result.items
    total.value = result.total
    // 后端 stats 必须带 knowledge_point_id：未选知识点时用列表第一个
    const statKp = filters.knowledge_id || knowledgeOptions.value[0]?.id
    stats.value = statKp ? await questionApi.stats(statKp) : null
  } catch (err) {
    error.value = err instanceof Error ? err.message : '题库加载失败'
  } finally {
    loading.value = false
  }
}

async function removeQuestion(row: Question): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除「${row.code}」前会校验是否被试卷或作答引用；被引用时拒绝删除并提示改为停用。确认继续？`,
      '删除题目',
      { type: 'warning', confirmButtonText: '删除' },
    )
  } catch {
    return
  }
  try {
    await questionApi.remove(row.id)
    ElMessage.success('题目已停用')
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

function goCreate(): void {
  if (!isAdmin.value) {
    void router.push({
      name: 'teach-question-requests',
      query: canRequestSelectedCourse.value ? { course_id: filters.course_id } : {},
    })
    return
  }
  void router.push({ path: '/teach/questions/new', query: { course_id: filters.course_id } })
}

function canRequestCourse(courseId: string): boolean {
  return isMockMode || teachingCourseIds.value.has(courseId)
}

function goEdit(row: Question): void {
  if (!isAdmin.value) {
    if (!canRequestCourse(row.course_id)) return
    void router.push({
      name: 'teach-question-requests',
      query: { course_id: row.course_id, question_id: row.id },
    })
    return
  }
  // 后端没有 GET /questions/{id}，编辑页靠 course_id + code 回查（C-02）
  void router.push({
    path: `/teach/questions/${row.id}/edit`,
    query: { code: row.code, course_id: row.course_id },
  })
}

function knowledgeName(question: Question): string {
  return knowledgeOptions.value.find((item) => item.id === question.knowledge_point_id)?.label.trim() ?? '—'
}

function resetFilters(): void {
  filters.knowledge_id = ''
  filters.difficulty = ''
  filters.question_type = ''
  filters.status = ''
  filters.keyword = ''
  page.value = 1
  void load()
}

watch(
  () => [filters.course_id],
  async () => {
    filters.knowledge_id = ''
    await loadTree()
    page.value = 1
    await load()
  },
)

watch(
  () => [filters.knowledge_id, filters.difficulty, filters.question_type, filters.status],
  () => {
    page.value = 1
    void load()
  },
)

onMounted(async () => {
  try {
    await loadCourses()
    await loadTree()
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '初始化失败'
    loading.value = false
  }
})
</script>

<template>
  <div class="kt-page">
    <PageHeader title="题库管理" subtitle="四种客观题：单选、多选、判断、填空。题干与答案一致性由服务端校验，前端只做体验优化。">
      <template #actions>
        <el-button :disabled="!filters.course_id || (!isAdmin && !canRequestSelectedCourse)" @click="importVisible = true">
          <el-icon><Upload /></el-icon>{{ isAdmin ? '批量导入' : 'CSV 导入申请' }}
        </el-button>
        <el-button type="primary" @click="goCreate">
          <el-icon><Plus /></el-icon>{{ isAdmin ? '新建题目' : '提交题目申请' }}
        </el-button>
      </template>
    </PageHeader>

    <el-alert
      class="approval-alert"
      type="warning"
      :closable="false"
      show-icon
      title="教师正式题库写操作必须走申请 + 管理员审核（BR-03～05）"
    >
      教师可在“题目申请”提交新增、修改、删除和状态变更，也可上传 CSV 生成待审核的批量导入申请。管理员批准后写入正式题目与版本。
      管理员仍可在本页直接维护，所有正式内容变更写版本与审计。
      <p v-if="!isAdmin && filters.course_id && !canRequestSelectedCourse">
        你当前未被安排教授这门课的任何班级。可请管理员直接维护题目，或由有权限的人员安排授课后再申请。
      </p>
    </el-alert>

    <div class="bank-layout">
      <section class="kt-card kt-card--pad">
        <div class="filters">
          <el-select v-model="filters.course_id" placeholder="课程" class="filters__item">
            <el-option v-for="course in courses" :key="course.id" :label="course.name" :value="course.id" />
          </el-select>
          <el-select v-model="filters.knowledge_id" placeholder="全部知识点" clearable class="filters__item">
            <el-option v-for="item in knowledgeOptions" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
          <el-select v-model="filters.question_type" placeholder="全部题型" clearable class="filters__item">
            <el-option v-for="item in questionTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="filters.difficulty" placeholder="全部难度" clearable class="filters__item">
            <el-option v-for="level in [1, 2, 3, 4, 5]" :key="level" :label="`难度 ${level}`" :value="String(level)" />
          </el-select>
          <el-select v-model="filters.status" placeholder="全部状态" clearable class="filters__item">
            <el-option label="草稿" value="draft" />
            <el-option label="已发布" value="published" />
            <el-option label="已停用" value="retired" />
          </el-select>
          <el-input
            v-model="filters.keyword"
            placeholder="搜索题干或编码"
            clearable
            class="filters__search"
            @keyup.enter="load"
            @clear="load"
          >
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
          <el-button @click="resetFilters">重置</el-button>
        </div>

        <AsyncState
          :loading="loading"
          :error="error"
          :empty="!rows.length && !loading"
          empty-text="没有匹配的题目，调整筛选条件或新建题目"
          @retry="load"
        >
          <el-table :data="rows" size="default">
            <el-table-column prop="code" label="编码" width="130">
              <template #default="{ row }">
                <span class="kt-mono code">{{ row.code }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="stem" label="题干" min-width="280" show-overflow-tooltip />
            <el-table-column label="知识点" width="130">
              <template #default="{ row }">{{ knowledgeName(row) }}</template>
            </el-table-column>
            <el-table-column label="题型" width="96">
              <template #default="{ row }">
                <QuestionTypeTag :type="row.question_type" />
              </template>
            </el-table-column>
            <el-table-column label="难度" width="110">
              <template #default="{ row }">
                <el-rate :model-value="row.difficulty" disabled :max="5" size="small" />
              </template>
            </el-table-column>
            <el-table-column label="状态" width="92">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'published' ? 'success' : row.status === 'draft' ? 'info' : 'warning'">
                  {{ row.status === 'published' ? '已发布' : row.status === 'draft' ? '草稿' : '已停用' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="创建时间" width="110">
              <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="128" fixed="right">
              <template #default="{ row }">
                <el-button v-if="isAdmin || canRequestCourse(row.course_id)" text size="small" type="primary" @click="goEdit(row)">{{ isAdmin ? '编辑' : '申请修改' }}</el-button>
                <span v-else class="kt-muted">未授课</span>
                <el-button v-if="isAdmin" text size="small" type="danger" @click="removeQuestion(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </AsyncState>

        <div v-if="total > size" class="pager">
          <el-pagination
            v-model:current-page="page"
            :page-size="size"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="load"
          />
        </div>
      </section>

      <aside class="bank-side">
        <div class="kt-card kt-card--pad">
          <EChart :option="statOption" :empty="!Object.values(stats?.by_type ?? {}).some((count) => count > 0)" empty-text="当前筛选下没有题目" height="240px" />
        </div>
        <div class="kt-card kt-card--pad">
          <div class="kt-section-title">题型构成</div>
          <div class="type-stats">
            <div v-for="item in questionTypeOptions" :key="item.value" class="type-stat">
              <QuestionTypeTag :type="item.value" />
              <span>{{ stats?.by_type[item.value] ?? 0 }} 道</span>
            </div>
          </div>
        </div>
      </aside>
    </div>

    <QuestionCsvImportDialog v-model="importVisible" :course-id="filters.course_id" :request-only="!isAdmin" @completed="isAdmin && load()" />
  </div>
</template>

<style scoped>
.bank-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  gap: 16px;
  align-items: start;
}

@media (max-width: 1180px) {
  .bank-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.filters {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.filters__item {
  width: 140px;
}

.filters__search {
  width: 220px;
}

.bank-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.type-stats {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.type-stat {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--kt-text-secondary);
}

.code {
  font-size: 12px;
  color: var(--kt-text-secondary);
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.approval-alert {
  margin-bottom: 14px;
}
</style>
