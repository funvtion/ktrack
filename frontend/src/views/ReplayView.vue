<script setup lang="ts">
import { computed, ref } from 'vue'
import type { EChartsOption } from 'echarts'
import { attemptApi, type ReplayResult } from '@/api'
import { readableError } from '@/utils/format'
import { parseObservations } from '@/utils/sequence'
import EChart from '@/components/EChart.vue'

/**
 * 整班序列重放（W0 联调靶子页的正式版）。
 *
 * 相对 W0 的三处修复：
 * 1. 输入逐项校验：空项 / 非 0-1 / 行长度不一致都明确报错，不再 `Number('') → 0`；
 * 2. 请求失败时先清空 `result`，旧结果绝不会被当成"最终掌握度"继续展示；
 * 3. 页面是公开路由，不依赖登录，方便在任意环境快速验证 engine 与 nginx 转发。
 */

const SAMPLE = '1,1,0,1,0,1,1,1\n0,0,1,0,1,1,0,1'

const text = ref(SAMPLE)
const result = ref<ReplayResult | null>(null)
const error = ref('')
const loading = ref(false)
const touched = ref(false)

const parsed = computed(() => parseObservations(text.value))
const fieldError = computed(() => (touched.value && !parsed.value.ok ? parsed.value.message : ''))
const canRun = computed(() => parsed.value.ok && !loading.value)

const rows = computed(() => {
  if (!result.value) return []
  return result.value.final_mastery.map((mastery, index) => ({
    index,
    mastery,
    next: result.value?.next_p_correct[index] ?? 0,
  }))
})

const chartOption = computed<EChartsOption>(() => {
  const trajectory = result.value?.mastery_trajectory ?? []
  const students = result.value?.n_students ?? 0
  const steps = Array.from({ length: trajectory.length }, (_, index) => `第 ${index} 步`)
  const palette = ['#2f6bff', '#14b8a6', '#f59e0b', '#8b5cf6', '#ef4444', '#0ea5e9']
  return {
    title: {
      text: '掌握度轨迹（第 0 行为先验 p_init）',
      left: 0,
      textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' },
    },
    tooltip: { trigger: 'axis', valueFormatter: (value) => Number(value).toFixed(4) },
    legend: { top: 24, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 4, textStyle: { fontSize: 11 } },
    grid: { left: 52, right: 20, top: 66, bottom: 30 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: steps,
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisLabel: { color: '#8a94a6', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 1,
      name: '掌握度',
      nameTextStyle: { color: '#8a94a6', fontSize: 11 },
      axisLabel: {
        color: '#8a94a6',
        fontSize: 11,
        formatter: (value: number) => `${Math.round(value * 100)}%`,
      },
      splitLine: { lineStyle: { color: '#eef1f7' } },
    },
    series: Array.from({ length: students }, (_, studentIndex) => ({
      name: `学生 ${studentIndex}`,
      type: 'line' as const,
      smooth: true,
      symbolSize: 5,
      data: trajectory.map((row) => row[studentIndex] ?? 0),
      lineStyle: { width: 2, color: palette[studentIndex % palette.length] },
      itemStyle: { color: palette[studentIndex % palette.length] },
    })),
  }
})

async function run(): Promise<void> {
  touched.value = true
  // 关键修复：发起请求前先清掉上一次的结果与错误，避免任何"旧结果残留"窗口
  result.value = null
  error.value = ''

  const current = parsed.value
  if (!current.ok) return

  loading.value = true
  try {
    result.value = await attemptApi.replay(current.sequences)
  } catch (err) {
    // 失败时再次确保结果为空：页面只会显示错误，不会显示"最终掌握度"
    result.value = null
    error.value = readableError(err)
  } finally {
    loading.value = false
  }
}

function resetSample(): void {
  text.value = SAMPLE
  result.value = null
  error.value = ''
  touched.value = false
}

function clearAll(): void {
  text.value = ''
  result.value = null
  error.value = ''
  touched.value = false
}
</script>

<template>
  <div class="replay">
    <header class="replay__top">
      <div class="replay__brand">
        <span class="replay__mark">KT</span>
        <div>
          <strong>KTrack · 知识追踪引擎联调</strong>
          <span>整班序列重放 / BKT 前向模型</span>
        </div>
      </div>
      <router-link to="/" class="replay__back">返回工作台</router-link>
    </header>

    <main class="replay__main">
      <section class="kt-card kt-card--pad">
        <h1 class="replay__title">整班序列重放</h1>
        <p class="replay__hint">
          每行一个学生的作答序列，<strong>1 为答对、0 为答错</strong>，用英文逗号分隔；所有行长度必须一致。
          缺失项会明确报错（形如 <code>1,,0</code> 不会被当成答错），不会污染掌握度。
        </p>

        <el-input
          v-model="text"
          type="textarea"
          :rows="7"
          class="replay__input"
          spellcheck="false"
          placeholder="1,1,0,1,0,1,1,1&#10;0,0,1,0,1,1,0,1"
          @input="touched = true"
        />

        <div class="replay__status">
          <span v-if="parsed.ok" class="replay__parsed">
            已解析：{{ parsed.students }} 名学生 × {{ parsed.steps }} 步
          </span>
          <span v-else class="replay__invalid">输入尚未通过校验</span>
          <span class="kt-muted replay__endpoint kt-mono">POST /api/v1/analytics/replay</span>
        </div>

        <p v-if="fieldError" class="replay__field-error">
          <el-icon><WarningFilled /></el-icon>
          {{ fieldError }}
        </p>

        <div class="replay__actions">
          <el-button type="primary" :loading="loading" :disabled="!canRun" @click="run">
            {{ loading ? '计算中…' : '重放并更新掌握度' }}
          </el-button>
          <el-button @click="resetSample">恢复示例</el-button>
          <el-button text @click="clearAll">清空</el-button>
        </div>
      </section>

      <el-alert
        v-if="error"
        type="error"
        :closable="false"
        show-icon
        class="replay__alert"
        title="重放请求失败"
        :description="`${error}（上一次的结果已清空，不在此展示）`"
      />

      <section v-if="result && !error" class="kt-card kt-card--pad replay__result">
        <div class="replay__result-head">
          <h2>最终掌握度</h2>
          <span class="kt-muted">{{ result.n_students }} 名学生 × {{ result.n_steps }} 步</span>
        </div>

        <el-table :data="rows" size="default">
          <el-table-column label="学生" width="100">
            <template #default="{ row }">学生 {{ row.index }}</template>
          </el-table-column>
          <el-table-column label="最终掌握度" width="180">
            <template #default="{ row }">
              <span class="kt-mono">{{ row.mastery.toFixed(4) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="占比例" min-width="200">
            <template #default="{ row }">
              <el-progress
                :percentage="Math.round(row.mastery * 100)"
                :stroke-width="8"
                :color="row.mastery >= 0.8 ? '#22c55e' : row.mastery >= 0.6 ? '#2f6bff' : row.mastery >= 0.4 ? '#f59e0b' : '#ef4444'"
              />
            </template>
          </el-table-column>
          <el-table-column label="下一步答对概率" width="160">
            <template #default="{ row }">
              <span class="kt-mono">{{ row.next.toFixed(4) }}</span>
            </template>
          </el-table-column>
        </el-table>

        <EChart class="replay__chart" :option="chartOption" :empty="!result.mastery_trajectory.length" height="320px" />
      </section>
    </main>
  </div>
</template>

<style scoped>
.replay {
  min-height: 100vh;
  background:
    radial-gradient(900px 420px at 10% 0%, rgba(47, 107, 255, 0.1), transparent 60%),
    var(--kt-bg);
  padding-bottom: 48px;
}

.replay__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 24px;
  background: rgba(255, 255, 255, 0.9);
  border-bottom: 1px solid var(--kt-border);
  backdrop-filter: blur(8px);
}

.replay__brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.replay__mark {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 13px;
  color: #0f1f3d;
  background: linear-gradient(135deg, #7dd3fc, #14b8a6);
}

.replay__brand div {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}

.replay__brand strong {
  font-size: 14.5px;
}

.replay__brand span {
  font-size: 11.5px;
  color: var(--kt-text-muted);
}

.replay__back {
  font-size: 12.5px;
}

.replay__main {
  max-width: 980px;
  margin: 0 auto;
  padding: 26px 20px 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.replay__title {
  font-size: 20px;
}

.replay__hint {
  margin: 8px 0 16px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--kt-text-secondary);
}

.replay__hint code {
  padding: 1px 5px;
  border-radius: 5px;
  background: #f2f5fa;
  font-family: ui-monospace, Consolas, monospace;
  font-size: 12px;
}

.replay__input :deep(textarea) {
  font-family: ui-monospace, 'Cascadia Code', Consolas, monospace;
  font-size: 13px;
  line-height: 1.7;
}

.replay__status {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 10px;
  font-size: 12px;
}

.replay__parsed {
  color: var(--kt-success);
}

.replay__invalid {
  color: var(--kt-warning);
}

.replay__endpoint {
  margin-left: auto;
  font-size: 11px;
}

.replay__field-error {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 10px 0 0;
  padding: 9px 12px;
  border-radius: 8px;
  background: #fff5f5;
  border: 1px solid #f6dddd;
  color: #c0392b;
  font-size: 12.5px;
  line-height: 1.6;
}

.replay__actions {
  display: flex;
  gap: 10px;
  margin-top: 16px;
}

.replay__alert {
  margin: 0;
}

.replay__result-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 12px;
}

.replay__result-head h2 {
  font-size: 16px;
}

.replay__chart {
  margin-top: 18px;
}
</style>
