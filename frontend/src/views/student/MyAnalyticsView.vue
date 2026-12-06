<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import type { EChartsOption } from 'echarts'
import {
  attemptApi,
  courseApi,
  learningApi,
  type AttemptHistoryItem,
  type Course,
  type ErrorStats,
  type LearningCurve,
} from '@/api'
import { useSessionStore } from '@/stores/session'
import { classifyMastery, levelColor, masteryColor, percent } from '@/utils/format'
import { causePieData } from '@/utils/learning'
import AsyncState from '@/components/AsyncState.vue'
import EChart from '@/components/EChart.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'

const session = useSessionStore()

const loading = ref(true)
const error = ref('')
const courses = ref<Course[]>([])
const courseId = ref('')
const days = ref(30)
const curve = ref<LearningCurve | null>(null)
const stats = ref<ErrorStats | null>(null)
const history = ref<AttemptHistoryItem[]>([])
let latestRequest = 0

const knowledgeRows = computed(() => {
  return (curve.value?.by_knowledge ?? [])
    .map((item) => {
      const last = item.points[item.points.length - 1]
      return {
        knowledge_id: item.knowledge_id,
        knowledge_name: item.knowledge_name,
        mastery: last?.mastery ?? 0,
        points: item.points,
      }
    })
    .sort((a, b) => b.mastery - a.mastery)
})

const averageMastery = computed(() => {
  if (!knowledgeRows.value.length) return 0
  return knowledgeRows.value.reduce((sum, row) => sum + row.mastery, 0) / knowledgeRows.value.length
})

const weakest = computed(() => knowledgeRows.value[knowledgeRows.value.length - 1] ?? null)
const strongest = computed(() => knowledgeRows.value[0] ?? null)

const accuracy = computed(() => {
  if (!history.value.length) return 0
  return history.value.reduce((sum, row) => sum + row.accuracy, 0) / history.value.length
})

const curveOption = computed<EChartsOption>(() => {
  const overall = curve.value?.overall ?? []
  const focus = [...knowledgeRows.value].slice(-3)
  const colors = ['#2f6bff', '#14b8a6', '#f59e0b', '#8b5cf6']
  const series = [
    {
      name: '平均掌握度',
      type: 'line' as const,
      smooth: true,
      symbolSize: 5,
      data: overall.map((point) => point.mastery),
      lineStyle: { width: 3, color: '#1e4fd8' },
      itemStyle: { color: '#1e4fd8' },
      areaStyle: { color: 'rgba(47,107,255,0.10)' },
    },
    ...focus.map((row, index) => ({
      name: row.knowledge_name,
      type: 'line' as const,
      smooth: true,
      symbolSize: 4,
      data: overall.map(({ date }) => row.points.find((point) => point.date === date)?.mastery ?? null),
      lineStyle: { width: 1.8, color: colors[(index + 1) % colors.length] },
      itemStyle: { color: colors[(index + 1) % colors.length] },
    })),
  ]
  return {
    title: {
      text: `掌握度变化（近 ${days.value} 天）`,
      left: 0,
      textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' },
    },
    tooltip: { trigger: 'axis', valueFormatter: (value) => `${(Number(value) * 100).toFixed(0)}%` },
    legend: { top: 26, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 4, textStyle: { fontSize: 11 } },
    grid: { left: 48, right: 20, top: 72, bottom: 30 },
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
    series,
  }
})

const masteryBarOption = computed<EChartsOption>(() => {
  const rows = [...knowledgeRows.value].reverse()
  return {
    title: {
      text: '各知识点当前掌握度',
      left: 0,
      textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' },
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      valueFormatter: (value) => `${(Number(value) * 100).toFixed(0)}%`,
    },
    grid: { left: 8, right: 46, top: 44, bottom: 8, containLabel: true },
    xAxis: {
      type: 'value',
      min: 0,
      max: 1,
      splitLine: { lineStyle: { color: '#eef1f7' } },
      axisLabel: { color: '#8a94a6', fontSize: 11, formatter: (value: number) => `${Math.round(value * 100)}%` },
    },
    yAxis: {
      type: 'category',
      data: rows.map((row) => row.knowledge_name),
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisTick: { show: false },
      axisLabel: { color: '#56637a', fontSize: 11.5 },
    },
    series: [
      {
        name: '掌握度',
        type: 'bar',
        barWidth: 12,
        data: rows.map((row) => ({
          value: row.mastery,
          itemStyle: { color: masteryColor(row.mastery), borderRadius: [0, 6, 6, 0] },
        })),
        label: {
          show: true,
          position: 'right',
          formatter: (params: { value?: unknown }) => percent(Number(params.value ?? 0)),
          fontSize: 11,
          color: '#56637a',
        },
      },
    ],
  }
})

const causePieOption = computed<EChartsOption>(() => {
  const data = causePieData(stats.value)
  return {
    title: { text: '错题错因构成', left: 0, textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' } },
    tooltip: { trigger: 'item', formatter: '{b}：{c} 道（{d}%）' },
    legend: { bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { fontSize: 11 } },
    series: [
      {
        name: '错因',
        type: 'pie',
        radius: ['40%', '66%'],
        center: ['50%', '48%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 6 },
        label: { show: false },
        data,
      },
    ],
  }
})

async function loadCourses(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const items: Course[] = []
    for (let page = 1; ; page += 1) {
      const result = await courseApi.list({ page, page_size: 100 })
      items.push(...result.items)
      if (!result.items.length || items.length >= result.total) break
    }
    courses.value = items
    courseId.value = items[0]?.id ?? ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : '学科列表加载失败'
  } finally {
    loading.value = false
  }
}

async function loadStats(): Promise<void> {
  const userId = session.user?.id
  const selectedCourse = courseId.value
  if (!userId || !selectedCourse) return
  const request = ++latestRequest
  loading.value = true
  error.value = ''
  try {
    const [curveData, errorStats, historyPage] = await Promise.all([
      learningApi.learningCurve(userId, days.value, undefined, selectedCourse),
      learningApi.errorStats(userId, selectedCourse),
      attemptApi.history(userId, 1, 20, selectedCourse),
    ])
    if (request !== latestRequest) return
    curve.value = curveData
    stats.value = errorStats
    history.value = historyPage.items
  } catch (err) {
    if (request === latestRequest) error.value = err instanceof Error ? err.message : '学情数据加载失败'
  } finally {
    if (request === latestRequest) loading.value = false
  }
}

function reload(): Promise<void> {
  return courseId.value ? loadStats() : loadCourses()
}

watch([courseId, days], loadStats)
onMounted(loadCourses)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="我的学情" subtitle="按学科查看掌握度、作答正确率和错因分布。时间范围用于筛选掌握度快照。">
      <template #actions>
        <div class="subject-filter">
          <span>学科</span>
          <el-select v-model="courseId" aria-label="学科" class="course-select" placeholder="选择学科" :disabled="!courses.length">
            <el-option v-for="course in courses" :key="course.id" :label="course.name" :value="course.id" />
          </el-select>
        </div>
        <el-select v-model="days" aria-label="掌握度时间范围" class="days-select" :disabled="!courseId">
          <el-option label="近 7 天" :value="7" />
          <el-option label="近 30 天" :value="30" />
          <el-option label="近 90 天" :value="90" />
        </el-select>
        <el-button :loading="loading" @click="reload">刷新</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" :empty="!courseId" empty-text="加入课程班后可按学科查看学情" @retry="reload">
      <div class="kt-grid kt-grid--4 analytics-stats">
        <StatCard label="平均掌握度" :value="knowledgeRows.length ? percent(averageMastery) : '—'" tone="primary" :hint="`覆盖 ${knowledgeRows.length} 个知识点`" />
        <StatCard label="最薄弱知识点" :value="weakest?.knowledge_name ?? '—'" tone="danger" :hint="weakest ? percent(weakest.mastery) : '暂无数据'" />
        <StatCard label="最强知识点" :value="strongest?.knowledge_name ?? '—'" tone="success" :hint="strongest ? percent(strongest.mastery) : '暂无数据'" />
        <StatCard label="平均正确率" :value="history.length ? percent(accuracy, 1) : '—'" tone="warning" :hint="history.length ? `最近 ${history.length} 次作答` : '暂无作答记录'" />
      </div>

      <section class="kt-card kt-card--pad analytics-section">
        <EChart :option="curveOption" :empty="!(curve?.overall.length)" empty-text="还没有作答记录" height="330px" />
      </section>

      <div class="kt-grid analytics-grid">
        <section class="kt-card kt-card--pad">
          <EChart :option="masteryBarOption" :empty="!knowledgeRows.length" empty-text="还没有掌握度快照" height="320px" />
        </section>
        <section class="kt-card kt-card--pad">
          <EChart :option="causePieOption" :empty="!stats?.total" empty-text="还没有错题" height="320px" />
        </section>
      </div>

      <section class="kt-card kt-card--pad analytics-section">
        <div class="kt-section-title">知识点清单</div>
        <el-table :data="knowledgeRows" size="small">
          <el-table-column prop="knowledge_name" label="知识点" min-width="180" />
          <el-table-column label="当前掌握度" width="200">
            <template #default="{ row }">
              <MasteryTag :value="row.mastery" show-bar />
            </template>
          </el-table-column>
          <el-table-column label="分档" width="130">
            <template #default="{ row }">
              <span :style="{ color: levelColor[classifyMastery(row.mastery)] }">
                {{ classifyMastery(row.mastery) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="下一步" min-width="200">
            <template #default="{ row }">
              <span class="kt-muted">
                {{ row.mastery >= 0.8 ? '保持练习即可' : row.mastery >= 0.6 ? '做 2–3 道综合题巩固' : '先回到定义与基础题' }}
              </span>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </AsyncState>
  </div>
</template>

<style scoped>
.subject-filter {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--kt-text-secondary);
  font-size: 14px;
}

.course-select {
  width: 200px;
}

.days-select {
  width: 130px;
}

.analytics-stats {
  margin-bottom: 16px;
}

.analytics-section {
  margin-bottom: 16px;
}

.analytics-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin-bottom: 16px;
}

@media (max-width: 1000px) {
  .analytics-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
