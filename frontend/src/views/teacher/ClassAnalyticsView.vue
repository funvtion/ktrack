<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { isMockMode } from '@/api/http'
import type { LearningArchive } from '@/api/learning'
import type { EChartsOption } from 'echarts'
import {
  adminApi,
  classApi,
  learningApi,
  type ClassGroup,
  type CauseCode,
  type GradeSummary,
  type LearningCurve,
  type MasteryTable,
  type WrongQuestion,
} from '@/api'
import { useSessionStore } from '@/stores/session'
import {
  causeOptions,
  classifyMastery,
  formatDateTime,
  levelColor,
  masteryColor,
  percent,
} from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import EChart from '@/components/EChart.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'

const route = useRoute()
const session = useSessionStore()
const canReviewWrong = computed(() => !isMockMode && session.roles.includes('teacher'))

const loading = ref(true)
const error = ref('')
const classes = ref<ClassGroup[]>([])
const classId = ref(String(route.query.class_id ?? ''))
const table = ref<MasteryTable | null>(null)
const summary = ref<GradeSummary | null>(null)
const curve = ref<LearningCurve | null>(null)
const curveStudent = ref('')
const exporting = ref(false)
const importing = ref(false)
const archiveList = ref<LearningArchive[]>([])
const archiveError = ref('')
const archiveInput = ref<HTMLInputElement | null>(null)
const wrongRows = ref<WrongQuestion[]>([])
const wrongPage = ref(1)
const wrongTotal = ref(0)
const wrongError = ref('')
let wrongRequest = 0
let dataRequest = 0
let curveRequest = 0

const cellDialog = ref(false)
const cellStudent = ref('')
const cellKnowledge = ref('')
const cellValue = ref<number | null>(null)

const matrixRows = computed(() => {
  if (!table.value) return []
  return table.value.students.map((student) => {
    const cells: Record<string, number | null> = {}
    table.value?.cells
      .filter((cell) => cell.student_id === student.id)
      .forEach((cell) => {
        cells[cell.knowledge_id] = cell.mastery
      })
    return { id: student.id, name: student.name, cells }
  })
})

const curveOption = computed<EChartsOption>(() => {
  const overall = curve.value?.overall ?? []
  const focus = (curve.value?.by_knowledge ?? []).slice(0, 4)
  const days = overall.map((point) => point.date)
  const colors = ['#1e4fd8', '#14b8a6', '#f59e0b', '#8b5cf6', '#ef4444']
  return {
    title: {
      text: `${curve.value?.student_name ?? ''} 的掌握度趋势`,
      left: 0,
      textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' },
    },
    tooltip: { trigger: 'axis', valueFormatter: (value) => `${(Number(value) * 100).toFixed(0)}%` },
    legend: { top: 24, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 4, textStyle: { fontSize: 11 } },
    grid: { left: 48, right: 20, top: 66, bottom: 28 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: overall.map((point) => point.date.slice(5)),
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisLabel: { color: '#8a94a6', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 1,
      name: '掌握度',
      nameTextStyle: { color: '#8a94a6', fontSize: 11 },
      axisLabel: { color: '#8a94a6', fontSize: 11, formatter: (value: number) => `${Math.round(value * 100)}%` },
      splitLine: { lineStyle: { color: '#eef1f7' } },
    },
    series: [
      {
        name: '平均',
        type: 'line',
        smooth: true,
        data: overall.map((point) => point.mastery),
        lineStyle: { width: 3, color: colors[0] },
        itemStyle: { color: colors[0] },
      },
      ...focus.map((row, index) => ({
        name: row.knowledge_name,
        type: 'line' as const,
        smooth: true,
        symbolSize: 4,
        data: days.map((day) => row.points.find((point) => point.date === day)?.mastery ?? null),
        lineStyle: { width: 1.6, color: colors[(index + 1) % colors.length] },
        itemStyle: { color: colors[(index + 1) % colors.length] },
      })),
    ],
  }
})

async function loadClasses(): Promise<void> {
  classes.value = await classApi.list()
  if (!classId.value && classes.value.length) classId.value = classes.value[0].id
}

async function loadData(): Promise<void> {
  const id = classId.value
  const request = ++dataRequest
  if (!id) {
    table.value = null
    summary.value = null
    curveStudent.value = ''
    curve.value = null
    loading.value = false
    return
  }
  loading.value = true
  error.value = ''
  archiveList.value = []
  archiveError.value = ''
  try {
    const [tableData, summaryData] = await Promise.all([
      learningApi.masteryTable(id),
      learningApi.gradeSummary(id),
    ])
    if (request !== dataRequest) return
    table.value = tableData
    summary.value = summaryData
    if (!tableData.students.some((student) => student.id === curveStudent.value)) {
      curveStudent.value = tableData.students[0]?.id ?? ''
    }
    await Promise.all([loadCurve(), loadArchives(id)])
  } catch (err) {
    if (request === dataRequest) {
      error.value = err instanceof Error ? err.message : '班级学情加载失败'
    }
  } finally {
    if (request === dataRequest) loading.value = false
  }
}

async function loadCurve(): Promise<void> {
  const id = classId.value
  const student = curveStudent.value
  const request = ++curveRequest
  curve.value = null
  if (!id || !student) return
  try {
    const data = await learningApi.learningCurve(student, 30, id)
    if (request === curveRequest && id === classId.value) curve.value = data
  } catch {
    if (request === curveRequest) curve.value = null
  }
}

async function loadArchives(id: string): Promise<void> {
  if (isMockMode) return
  try {
    const list = await learningApi.archives(id)
    if (id === classId.value) archiveList.value = list
  } catch (err) {
    if (id === classId.value) {
      archiveError.value = err instanceof Error ? err.message : '学情归档加载失败'
    }
  }
}

async function loadWrong(): Promise<void> {
  const request = ++wrongRequest
  const student = curveStudent.value
  const id = classId.value
  wrongRows.value = []
  wrongTotal.value = 0
  wrongError.value = ''
  if (!student || !id || !canReviewWrong.value) return
  try {
    const result = await learningApi.studentWrongQuestions(student, id, wrongPage.value)
    if (request !== wrongRequest) return
    wrongRows.value = result.items
    wrongTotal.value = result.total
  } catch (err) {
    if (request === wrongRequest) wrongError.value = err instanceof Error ? err.message : '错题加载失败'
  }
}

async function labelWrong(row: WrongQuestion, cause: CauseCode): Promise<void> {
  try {
    row.cause = (await learningApi.setCause(row.id, cause)).cause
    ElMessage.success('错因已更新')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '错因更新失败')
  }
}

async function importCsv(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  const id = classId.value
  if (!file || !id) return
  if (file.size > 2_000_000) {
    ElMessage.error('请选择不超过 2 MB 的学情 CSV 文件')
    return
  }
  importing.value = true
  try {
    const result = await learningApi.importArchive(id, await file.text())
    ElMessage.success(result.skipped ? '该 CSV 已归档' : '学情已归档')
    if (id === classId.value) await loadArchives(id)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '归档导入失败')
  } finally {
    importing.value = false
  }
}

async function downloadArchive(id: string): Promise<void> {
  try {
    await learningApi.downloadArchive(classId.value, id)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '下载归档失败')
  }
}

function studentMastery(studentId: string): number | null {
  const values = (table.value?.cells ?? [])
    .filter((cell) => cell.student_id === studentId && cell.mastery !== null)
    .map((cell) => cell.mastery as number)
  return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null
}

function cellBackground(value: number | null): string {
  if (value === null) return '#f4f6fa'
  return `${masteryColor(value)}22`
}

function cellForeground(value: number | null): string {
  if (value === null) return '#97a1b3'
  return levelColor[classifyMastery(value)]
}

function openCell(studentName: string, knowledgeName: string, value: number | null): void {
  cellStudent.value = studentName
  cellKnowledge.value = knowledgeName
  cellValue.value = value
  cellDialog.value = true
}

async function exportCsv(): Promise<void> {
  if (!classId.value) return
  exporting.value = true
  try {
    await adminApi.exportCsv('class', classId.value)
    ElMessage.success('已开始下载 CSV')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exporting.value = false
  }
}

watch(classId, loadData)

onMounted(async () => {
  loading.value = true
  try {
    await loadClasses()
    await loadData()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '初始化失败'
    loading.value = false
  }
})

watch(curveStudent, loadCurve)
watch([classId, curveStudent], () => {
  wrongPage.value = 1
  void loadWrong()
})
</script>

<template>
  <div class="kt-page">
    <PageHeader title="班级学情" subtitle="知识点 × 学生掌握度矩阵（热力图降级版：表格必须可读，颜色只是辅助）。点击单元格看单点，选中学生看曲线。">
      <template #actions>
        <el-select v-model="classId" class="class-select" placeholder="选择班级">
          <el-option v-for="cls in classes" :key="cls.id" :label="`${cls.name}（${cls.course_name}）`" :value="cls.id" />
        </el-select>
        <el-button :loading="exporting" @click="exportCsv">
          <el-icon><Download /></el-icon>导出 CSV
        </el-button>
        <template v-if="!isMockMode">
          <input ref="archiveInput" type="file" hidden accept=".csv,text/csv" @change="importCsv" />
          <el-button :disabled="!classId" :loading="importing" @click="archiveInput?.click()">导入学情归档</el-button>
        </template>
        <el-button @click="loadData">刷新</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="loadData">
      <div class="kt-grid kt-grid--4 summary-stats">
        <StatCard label="学生人数" :value="summary?.student_count ?? 0" unit="人" tone="primary" />
        <StatCard label="班级平均分" :value="summary?.average_score ?? '—'" unit="分" tone="success" hint="正式试卷得分折算为百分制" />
        <StatCard label="及格率" :value="percent(summary?.pass_rate)" tone="warning" hint="正式试卷得分 ≥ 60 分" />
        <StatCard label="知识点数" :value="table?.knowledge.length ?? 0" unit="个" tone="info" />
      </div>

      <section v-if="!isMockMode && classId" class="kt-card kt-card--pad matrix-section">
        <div class="kt-section-title">学情归档</div>
        <p v-if="archiveError" role="alert">{{ archiveError }}</p>
        <p v-else-if="!archiveList.length" class="kt-muted">该班暂无归档</p>
        <ul v-else>
          <li v-for="archive in archiveList" :key="archive.id">
            {{ formatDateTime(archive.created_at) }}
            <el-button text @click="downloadArchive(archive.id)">下载 CSV</el-button>
          </li>
        </ul>
      </section>

      <section class="kt-card kt-card--pad matrix-section">
        <div class="matrix-head">
          <div class="kt-section-title">掌握度矩阵</div>
          <div class="legend">
            <span class="legend__item"><i :style="{ background: levelColor['熟练'] }" />熟练 ≥ 80%</span>
            <span class="legend__item"><i :style="{ background: levelColor['基本掌握'] }" />基本掌握 ≥ 60%</span>
            <span class="legend__item"><i :style="{ background: levelColor['不稳定'] }" />不稳定 ≥ 40%</span>
            <span class="legend__item"><i :style="{ background: levelColor['未掌握'] }" />未掌握 &lt; 40%</span>
            <span class="legend__item"><i style="background: #d7deea" />无数据</span>
          </div>
        </div>

        <el-empty v-if="!matrixRows.length" description="班级还没有学生或知识点数据" :image-size="80" />
        <div v-else class="matrix-scroll">
          <table class="matrix">
            <thead>
              <tr>
                <th class="matrix__student">学生</th>
                <th v-for="kp in table?.knowledge ?? []" :key="kp.id">{{ kp.name }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in matrixRows" :key="row.id">
                <td class="matrix__student">
                  <el-button text size="small" @click="curveStudent = row.id">{{ row.name }}</el-button>
                </td>
                <td
                  v-for="kp in table?.knowledge ?? []"
                  :key="kp.id"
                  class="matrix__cell"
                  :style="{ background: cellBackground(row.cells[kp.id]), color: cellForeground(row.cells[kp.id]) }"
                  @click="openCell(row.name, kp.name, row.cells[kp.id])"
                >
                  {{ row.cells[kp.id] === null || row.cells[kp.id] === undefined ? '—' : percent(row.cells[kp.id]) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section v-if="canReviewWrong && curveStudent" class="kt-card kt-card--pad matrix-section">
        <div class="kt-section-title">所选学生的错题</div>
        <p v-if="wrongError" role="alert">{{ wrongError }}</p>
        <el-table v-else :data="wrongRows" size="small" empty-text="暂无错题">
          <el-table-column prop="question.stem" label="题目" min-width="160" />
          <el-table-column prop="knowledge_name" label="知识点" min-width="100" />
          <el-table-column label="错因" min-width="164">
            <template #default="{ row }">
              <el-select :model-value="row.cause ?? ''" placeholder="未归类" size="small" @change="labelWrong(row, $event)">
                <el-option v-for="item in causeOptions" :key="item.value" :value="item.value" :label="item.label" />
              </el-select>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination v-if="wrongTotal > 10" v-model:current-page="wrongPage" :total="wrongTotal" :page-size="10" layout="prev, pager, next" @current-change="loadWrong" />
      </section>

      <div class="kt-grid analytics-grid">
        <section class="kt-card kt-card--pad">
          <div class="curve-head">
            <div class="kt-section-title">个人学习曲线</div>
            <el-select v-model="curveStudent" size="small" placeholder="选择学生" class="student-select">
              <el-option v-for="student in table?.students ?? []" :key="student.id" :label="student.name" :value="student.id" />
            </el-select>
          </div>
          <EChart :option="curveOption" :empty="!(curve?.overall.length)" empty-text="该学生还没有作答记录" height="300px" />
        </section>

        <section class="kt-card kt-card--pad">
          <div class="kt-section-title">成绩排名</div>
          <el-table :data="summary?.ranking ?? []" size="small" max-height="320">
            <el-table-column prop="rank" label="#" width="52" />
            <el-table-column prop="name" label="学生" min-width="90" />
            <el-table-column label="平均分" width="90">
              <template #default="{ row }">
                <strong :style="{ color: row.average_score >= 80 ? '#22c55e' : row.average_score >= 60 ? '#2f6bff' : '#ef4444' }">
                  {{ row.average_score }}
                </strong>
              </template>
            </el-table-column>
            <el-table-column label="作答次数" width="90">
              <template #default="{ row }">{{ row.attempts }}</template>
            </el-table-column>
            <el-table-column label="掌握度" width="130">
              <template #default="{ row }">
                <MasteryTag :value="studentMastery(row.student_id)" />
              </template>
            </el-table-column>
          </el-table>
        </section>
      </div>
    </AsyncState>

    <el-dialog v-model="cellDialog" title="掌握度详情" width="380px">
      <el-descriptions :column="1" border>
        <el-descriptions-item label="学生">{{ cellStudent }}</el-descriptions-item>
        <el-descriptions-item label="知识点">{{ cellKnowledge }}</el-descriptions-item>
        <el-descriptions-item label="掌握度">
          {{ cellValue === null ? '无作答数据' : percent(cellValue, 1) }}
        </el-descriptions-item>
        <el-descriptions-item label="分档">
          {{ cellValue === null ? '无数据' : classifyMastery(cellValue) }}
        </el-descriptions-item>
      </el-descriptions>
      <p class="cell-hint kt-muted">
        无数据的单元格表示该生在该知识点上没有任何作答；它既不是 0 分，也不应参与均值计算。
      </p>
    </el-dialog>
  </div>
</template>

<style scoped>
.class-select {
  width: 240px;
}

.summary-stats {
  margin-bottom: 16px;
}

.matrix-section {
  margin-bottom: 16px;
}

.matrix-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.matrix-head .kt-section-title {
  margin-bottom: 6px;
}

.legend {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
  color: var(--kt-text-muted);
}

.legend__item {
  display: flex;
  align-items: center;
  gap: 5px;
}

.legend__item i {
  width: 9px;
  height: 9px;
  border-radius: 3px;
  display: inline-block;
}

.matrix-scroll {
  overflow-x: auto;
  margin-top: 10px;
}

.matrix {
  width: 100%;
  border-collapse: separate;
  border-spacing: 4px;
  min-width: 720px;
}

.matrix th {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--kt-text-muted);
  padding: 6px 8px;
  text-align: center;
  white-space: nowrap;
}

.matrix td {
  text-align: center;
  font-size: 11.5px;
  padding: 9px 8px;
  border-radius: 7px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition: filter 0.15s ease;
}

.matrix__cell:hover {
  filter: brightness(0.96);
}

.matrix__student {
  text-align: left !important;
  white-space: nowrap;
  color: var(--kt-text);
  font-weight: 500;
}

.analytics-grid {
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr);
  margin-bottom: 24px;
}

@media (max-width: 1050px) {
  .analytics-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.curve-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.student-select {
  width: 130px;
}

.cell-hint {
  margin: 12px 0 0;
  font-size: 11.5px;
  line-height: 1.7;
}
</style>
