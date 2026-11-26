<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { EChartsOption } from 'echarts'
import { adminApi } from '@/api'
import type { AdminBasicStats as AdminStats } from '@/api/adminTypes'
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
    { name: '知识点', value: stats.value?.knowledge_point_count ?? 0 },
    { name: '班级', value: stats.value?.class_count ?? 0 },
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
          itemStyle: { color: ['#2f6bff', '#14b8a6', '#f59e0b', '#8b5cf6'][index], borderRadius: [0, 6, 6, 0] },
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
    <PageHeader title="数据看板" subtitle="查看用户、课程、正式作答和掌握度统计。">
      <template #actions>
        <el-button :loading="loading" @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <div class="kt-grid kt-grid--4 stats-row">
        <StatCard label="用户总数" :value="stats?.user_count ?? 0" unit="人" tone="primary" hint="包含正常及已停用账号" />
        <StatCard label="课程数" :value="stats?.course_count ?? 0" unit="门" tone="success" />
        <StatCard label="题目总量" :value="stats?.question_count ?? 0" unit="道" tone="warning" />
        <StatCard label="知识点" :value="stats?.knowledge_point_count ?? '—'" unit="个" tone="info" />
      </div>

      <div class="kt-grid kt-grid--3 stats-row">
        <StatCard label="正式作答" :value="stats?.attempt_count ?? '—'" unit="份" tone="primary" />
        <StatCard label="平均掌握度" :value="percent(stats?.avg_mastery)" tone="success" />
        <StatCard label="今日提交学生" :value="stats?.active_today ?? '—'" unit="人" tone="info" />
      </div>

      <div class="kt-grid kt-grid--4 stats-row">
        <StatCard label="学生" :value="stats?.student_count ?? 0" unit="人" tone="success" />
        <StatCard label="教师" :value="stats?.teacher_count ?? 0" unit="人" tone="primary" />
        <StatCard label="管理员" :value="stats?.admin_count ?? 0" unit="人" tone="danger" hint="含当前账号" />
        <StatCard label="班级" :value="stats?.class_count ?? '—'" unit="个" tone="warning" />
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
          <el-descriptions-item label="用户与角色">
            用户总数包含已停用账号；各角色按当前角色关联计数。历史多角色账号可能同时计入多个角色。
          </el-descriptions-item>
          <el-descriptions-item label="题目总量">
            包含草稿、已发布和停用题目，排除软删除；课程、知识点和班级按现有记录统计。
          </el-descriptions-item>
          <el-descriptions-item label="作答与掌握度">
            按正式试卷提交计数。掌握度取每名学生在各知识点的最新快照，再求平均。今日人数按北京时间去重。
          </el-descriptions-item>
          <el-descriptions-item label="数据来源">
            关闭 Mock 时读取当前数据库，点击刷新重新统计。演示模式数据仅用于界面演示。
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
