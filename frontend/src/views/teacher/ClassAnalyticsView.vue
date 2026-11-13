<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { EChartsOption } from 'echarts'
import {
  adminApi,
  classApi,
  learningApi,
  type ClassGroup,
  type GradeSummary,
  type LearningCurve,
  type MasteryTable,
} from '@/api'
import {
  classifyMastery,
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

const loading = ref(true)
const error = ref('')
const classes = ref<ClassGroup[]>([])
const classId = ref(String(route.query.class_id ?? ''))
const table = ref<MasteryTable | null>(null)
const summary = ref<GradeSummary | null>(null)
const curve = ref<LearningCurve | null>(null)
const curveStudent = ref('')
const exporting = ref(false)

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
        data: row.points.map((point) => point.mastery),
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
  if (!classId.value) return
  loading.value = true
  error.value = ''
  try {
    const [tableData, summaryData] = await Promise.all([
      learningApi.masteryTable(classId.value),
      learningApi.gradeSummary(classId.value),
    ])
    table.value = tableData
    summary.value = summaryData
    if (!curveStudent.value && tableData.students.length) {
      curveStudent.value = tableData.students[0].id
    }
    if (curveStudent.value) await loadCurve()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '班级学情加载失败'
  } finally {
    loading.value = false
  }
}

async function loadCurve(): Promise<void> {
  if (!curveStudent.value) return
  try {
    curve.value = await learningApi.learningCurve(curveStudent.value, 30)
  } catch {
    curve.value = null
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
        <el-button @click="loadData">刷新</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="loadData">
      <div class="kt-grid kt-grid--4 summary-stats">
        <StatCard label="学生人数" :value="summary?.student_count ?? 0" unit="人" tone="primary" />
        <StatCard label="班级平均分" :value="summary?.average_score ?? 0" unit="分" tone="success" hint="按历史作答正确率折算" />
        <StatCard label="及格率" :value="percent(summary?.pass_rate ?? 0)" tone="warning" hint="平均正确率 ≥ 60%" />
        <StatCard label="知识点数" :value="table?.knowledge.length ?? 0" unit="个" tone="info" />
      </div>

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
