<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { EChartsOption } from 'echarts'
import { adminApi, type AdminStats } from '@/api'
import { percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import EChart from '@/components/EChart.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'

const loading = ref(true)
const error = ref('')
const stats = ref<AdminStats | null>(null)

const roleOption = computed<EChartsOption>(() => {
  const data = [
    { name: '学生', value: stats.value?.student_count ?? 0 },
    { name: '教师', value: stats.value?.teacher_count ?? 0 },
    { name: '管理员', value: stats.value?.admin_count ?? 0 },
  ]
  return {
    title: { text: '账号角色构成', left: 0, textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' } },
    tooltip: { trigger: 'item', formatter: '{b}：{c} 人（{d}%）' },
    legend: { bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { fontSize: 11 } },
    color: ['#2f6bff', '#14b8a6', '#f59e0b'],
    series: [
      {
        name: '角色',
        type: 'pie',
        radius: ['44%', '70%'],
        center: ['50%', '46%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 6 },
        label: { show: true, formatter: '{b}\n{c}', fontSize: 11, color: '#56637a' },
        data,
      },
    ],
  }
})

const contentOption = computed<EChartsOption>(() => {
  const rows = [
    { name: '课程', value: stats.value?.course_count ?? 0 },
    { name: '题目', value: stats.value?.question_count ?? 0 },
    { name: '作答', value: stats.value?.attempt_count ?? 0 },
  ]
  return {
    title: { text: '内容规模', left: 0, textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' } },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (value) => `${value}` },
    grid: { left: 16, right: 24, top: 46, bottom: 16, containLabel: true },
    xAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef1f7' } }, axisLabel: { color: '#8a94a6', fontSize: 11 } },
    yAxis: {
      type: 'category',
      data: rows.map((row) => row.name),
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisTick: { show: false },
      axisLabel: { color: '#56637a', fontSize: 12 },
    },
    series: [
      {
        name: '数量',
        type: 'bar',
        barWidth: 18,
        data: rows.map((row, index) => ({
          value: row.value,
          itemStyle: { color: ['#2f6bff', '#14b8a6', '#f59e0b'][index], borderRadius: [0, 6, 6, 0] },
        })),
        label: { show: true, position: 'right', fontSize: 11, color: '#56637a' },
      },
    ],
  }
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    stats.value = await adminApi.stats()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '看板数据加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="数据看板" subtitle="平台规模与全局掌握度的概览指标；统计口径见页面底部说明，避免与学情页出现两个不同的「平均掌握度」。">
      <template #actions>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <div class="kt-grid kt-grid--4 stats-row">
        <StatCard label="用户总数" :value="stats?.user_count ?? 0" unit="人" tone="primary" :hint="`今日活跃 ${stats?.active_today ?? 0} 人`" />
        <StatCard label="课程数" :value="stats?.course_count ?? 0" unit="门" tone="success" />
        <StatCard label="题目总量" :value="stats?.question_count ?? 0" unit="道" tone="warning" />
        <StatCard label="作答总量" :value="stats?.attempt_count ?? 0" unit="次" tone="info" />
      </div>

      <div class="kt-grid kt-grid--4 stats-row">
        <StatCard label="学生" :value="stats?.student_count ?? 0" unit="人" tone="success" />
        <StatCard label="教师" :value="stats?.teacher_count ?? 0" unit="人" tone="primary" />
        <StatCard label="管理员" :value="stats?.admin_count ?? 0" unit="人" tone="danger" hint="含当前账号" />
        <StatCard label="全局平均掌握度" :value="percent(stats?.avg_mastery)" tone="warning" hint="所有学生所有知识点" />
      </div>

      <div class="kt-grid stats-charts">
        <section class="kt-card kt-card--pad">
          <EChart :option="roleOption" :empty="!(stats?.user_count)" empty-text="还没有用户数据" height="300px" />
        </section>
        <section class="kt-card kt-card--pad">
          <EChart :option="contentOption" :empty="!(stats?.question_count || stats?.course_count)" empty-text="还没有内容数据" height="300px" />
        </section>
      </div>

      <section class="kt-card kt-card--pad">
        <div class="kt-section-title">指标口径</div>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="平均掌握度">
            取 <span class="kt-mono">mastery_snapshots</span> 或当前掌握度表中所有
            (学生 × 知识点) 非空值的算术平均；无作答记录的知识点不计入分母。
          </el-descriptions-item>
          <el-descriptions-item label="作答总量">
            按 <span class="kt-mono">attempts</span> 行数统计，包含历史演示数据与本次会话提交。
          </el-descriptions-item>
          <el-descriptions-item label="今日活跃">
            当日有登录或提交作答的去重用户数（演示数据中是固定值）。
          </el-descriptions-item>
          <el-descriptions-item label="数据来源">
            学生与课程来自种子数据；作答会随演示实时累加，因此刷新后数字会变化，这是预期行为。
          </el-descriptions-item>
        </el-descriptions>
      </section>
    </AsyncState>
  </div>
</template>

<style scoped>
.stats-row {
  margin-bottom: 16px;
}

.stats-charts {
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin-bottom: 16px;
}

@media (max-width: 1000px) {
  .stats-charts {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
