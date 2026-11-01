<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { EChartsOption } from 'echarts'
import {
  courseApi,
  questionApi,
  type Course,
  type KnowledgeNode,
  type Question,
  type QuestionStats,
  type QuestionType,
} from '@/api'
import { formatDate, questionTypeOptions } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import EChart from '@/components/EChart.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const route = useRoute()
const router = useRouter()

const loading = ref(true)
const error = ref('')
const rows = ref<Question[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(10)

const courses = ref<Course[]>([])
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
const importText = ref('')
const importReport = ref<{ created: number; failed: { row: number; message: string }[] } | null>(null)
const importing = ref(false)

const statOption = computed<EChartsOption>(() => {
  const byDifficulty = stats.value?.by_difficulty ?? {}
  const levels = ['1', '2', '3', '4', '5']
  return {
    title: {
      text: `难度分布${stats.value ? `（${stats.value.knowledge_name}）` : ''}`,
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
  const result = await courseApi.list({ page: 1, size: 50 })
  courses.value = result.items
  if (!filters.course_id && result.items.length) filters.course_id = result.items[0].id
}

async function loadTree(): Promise<void> {
  if (!filters.course_id) {
    tree.value = []
    return
  }
  tree.value = await courseApi.tree(filters.course_id)
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await questionApi.list({
      page: page.value,
      size: size.value,
      course_id: filters.course_id || undefined,
      knowledge_id: filters.knowledge_id || undefined,
      difficulty: filters.difficulty ? Number(filters.difficulty) : undefined,
      question_type: filters.question_type || undefined,
      status: filters.status || undefined,
      keyword: filters.keyword || undefined,
    })
    rows.value = result.items
    total.value = result.total
    stats.value = await questionApi.stats(filters.knowledge_id || undefined)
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
  void router.push({ path: '/teach/questions/new', query: { course_id: filters.course_id } })
}

function goEdit(row: Question): void {
  void router.push(`/teach/questions/${row.id}/edit`)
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

const typeAlias: Record<string, QuestionType> = {
  单选题: 'single_choice',
  多选题: 'multiple_choice',
  判断题: 'true_false',
  填空题: 'fill_blank',
}

function parseCsv(text: string): Record<string, unknown>[] {
  const lines = text.split(/\r?\n/).filter((line) => line.trim())
  if (lines.length < 2) return []
  const header = lines[0].split(',').map((cell) => cell.trim())
  return lines.slice(1).map((line) => {
    const cells = line.split(',')
    const row: Record<string, unknown> = {}
    header.forEach((key, index) => {
      row[key] = (cells[index] ?? '').trim()
    })
    return row
  })
}

function rowToPayload(row: Record<string, unknown>): Record<string, unknown> {
  const code = String(row.knowledge_code ?? '')
  const knowledge = knowledgeOptions.value.find((item) => item.id === code || item.label.trim() === code)
  const typeRaw = String(row.question_type ?? 'single_choice')
  const questionType = typeAlias[typeRaw] ?? (typeRaw as QuestionType)
  const answerRaw = String(row.answer ?? '')
  const optionsRaw = String(row.options ?? '')
  const options = optionsRaw
    ? optionsRaw.split('|').map((part) => {
        const [key, ...rest] = part.split(':')
        return { key: key.trim(), text: rest.join(':').trim() }
      })
    : null

  let correctAnswer: Record<string, unknown> = {}
  if (questionType === 'multiple_choice') correctAnswer = { keys: answerRaw.split('|').map((item) => item.trim()) }
  else if (questionType === 'true_false') correctAnswer = { value: answerRaw.trim() === '正确' || answerRaw.trim().toLowerCase() === 'true' }
  else if (questionType === 'fill_blank') correctAnswer = { text: answerRaw }
  else correctAnswer = { key: answerRaw.trim() }

  return {
    course_id: filters.course_id,
    knowledge_point_id: knowledge?.id ?? '',
    code: String(row.code ?? ''),
    question_type: questionType,
    stem: String(row.stem ?? ''),
    options,
    correct_answer: correctAnswer,
    difficulty: Number(row.difficulty ?? 3),
    status: 'draft',
  }
}

async function submitImport(): Promise<void> {
  if (!importText.value.trim()) {
    ElMessage.warning('请先粘贴 CSV 内容或选择文件')
    return
  }
  const parsed = parseCsv(importText.value)
  if (!parsed.length) {
    ElMessage.warning('没有解析到数据行（至少需要表头 + 1 行）')
    return
  }
  importing.value = true
  try {
    const report = await questionApi.importRows(parsed.map(rowToPayload))
    importReport.value = report
    ElMessage.success(`导入完成：成功 ${report.created} 行`)
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导入失败')
  } finally {
    importing.value = false
  }
}

function downloadTemplate(): void {
  const content = [
    'code,knowledge_code,question_type,stem,difficulty,options,answer',
    'Q-NEW-1,kp-linear,单选题,方程 x + 1 = 3 的解是？,1,A:x = 1|B:x = 2|C:x = 3,B',
    'Q-NEW-2,kp-quad,多选题,下列属于一元二次方程的有？,4,A:x²=1|B:2x=1|C:x²+x=0,A|C',
    'Q-NEW-3,kp-func,判断题,函数是一一对应的关系。,2,T:正确|F:错误,错误',
    'Q-NEW-4,kp-alg,填空题,合并同类项 2a + 3a = ______。,2,,5a',
  ].join('\n')
  const blob = new Blob([`\uFEFF${content}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'ktrack-questions-template.csv'
  anchor.click()
  URL.revokeObjectURL(url)
}

async function onFileChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  importText.value = await file.text()
  ElMessage.success(`已读取 ${file.name}`)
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
        <el-button @click="importVisible = true">
          <el-icon><Upload /></el-icon>批量导入
        </el-button>
        <el-button type="primary" @click="goCreate">
          <el-icon><Plus /></el-icon>新建题目
        </el-button>
      </template>
    </PageHeader>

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
            <el-table-column prop="knowledge_name" label="知识点" width="130" />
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
                <el-button text size="small" type="primary" @click="goEdit(row)">编辑</el-button>
                <el-button text size="small" type="danger" @click="removeQuestion(row)">删除</el-button>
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
          <EChart :option="statOption" :empty="!stats?.total" empty-text="当前筛选下没有题目" height="240px" />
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

    <el-dialog v-model="importVisible" title="批量导入题目" width="640px">
      <el-alert type="info" :closable="false" show-icon class="import-alert" title="CSV 列：code, knowledge_code, question_type, stem, difficulty, options, answer">
        <div class="import-help">
          <p>options 用 <span class="kt-mono">|</span> 分隔选项，写作 <span class="kt-mono">A:选项内容|B:选项内容</span>；</p>
          <p>多选题 answer 用 <span class="kt-mono">|</span> 分隔；判断题 answer 填「正确 / 错误」；填空题 answer 填参考答案。</p>
        </div>
      </el-alert>

      <div class="import-actions">
        <el-button size="small" @click="downloadTemplate">下载 CSV 模板</el-button>
        <label class="import-file">
          <input type="file" accept=".csv,text/csv" @change="onFileChange" />
          <el-button size="small" text type="primary">选择 CSV 文件</el-button>
        </label>
      </div>

      <el-input v-model="importText" type="textarea" :rows="8" placeholder="粘贴 CSV 内容，或点击上方选择文件" class="import-text" />

      <div v-if="importReport" class="import-report">
        <el-alert
          :type="importReport.failed.length ? 'warning' : 'success'"
          :closable="false"
          show-icon
          :title="`成功 ${importReport.created} 行，失败 ${importReport.failed.length} 行`"
        />
        <el-table v-if="importReport.failed.length" :data="importReport.failed" size="small" max-height="180">
          <el-table-column prop="row" label="行号" width="80" />
          <el-table-column prop="message" label="错误原因" />
        </el-table>
      </div>

      <template #footer>
        <el-button @click="importVisible = false">关闭</el-button>
        <el-button type="primary" :loading="importing" @click="submitImport">开始导入</el-button>
      </template>
    </el-dialog>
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

.import-alert {
  margin-bottom: 14px;
}

.import-help p {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.7;
}

.import-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 10px;
}

.import-file input {
  display: none;
}

.import-text :deep(textarea) {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}

.import-report {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
</style>
