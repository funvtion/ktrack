<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { EChartsOption } from 'echarts'
import {
  courseApi,
  learningApi,
  type CauseCode,
  type ErrorStats,
  type KnowledgePoint,
  type WrongQuestion,
} from '@/api'
import { useSessionStore } from '@/stores/session'
import { isMockMode } from '@/api/http'
import type { WrongExplanation } from '@/api/learning'
import { causeLabel, causeOptions, formatDateTime, percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import CauseTag from '@/components/CauseTag.vue'
import EChart from '@/components/EChart.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const route = useRoute()
const session = useSessionStore()

const loading = ref(true)
const error = ref('')
const rows = ref<WrongQuestion[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(10)

const filters = reactive({
  knowledge_id: String(route.query.knowledge_id ?? ''),
  cause: '',
  status: '',
})

const knowledgeOptions = ref<KnowledgePoint[]>([])
const stats = ref<ErrorStats | null>(null)

const retryVisible = ref(false)
const retryTarget = ref<WrongQuestion | null>(null)
const retryAnswer = ref<string[]>([])
const retrying = ref(false)
const pendingRetries = new Map<string, Map<string, string>>()
const explanationVisible = ref(false)
const explanation = ref<WrongExplanation | null>(null)
const explanationError = ref('')
let explanationRequest = 0

const causePieOption = computed<EChartsOption>(() => {
  const data = (stats.value?.by_cause ?? [])
    .filter((item) => item.count > 0)
    .map((item) => ({ name: causeLabel[item.cause], value: item.count }))
  return {
    title: { text: '错因分布', left: 0, textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' } },
    tooltip: { trigger: 'item', formatter: '{b}：{c} 道（{d}%）' },
    legend: { bottom: 0, icon: 'circle', itemWidth: 8, itemHeight: 8, textStyle: { fontSize: 11 } },
    series: [
      {
        name: '错因',
        type: 'pie',
        radius: ['42%', '68%'],
        center: ['50%', '46%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 6 },
        label: { show: false },
        data,
      },
    ],
  }
})

const knowledgeBarOption = computed<EChartsOption>(() => {
  const rowsData = [...(stats.value?.by_knowledge ?? [])].sort((a, b) => b.count - a.count).slice(0, 6)
  return {
    title: { text: '薄弱知识点错题数', left: 0, textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' } },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 8, right: 16, top: 44, bottom: 8, containLabel: true },
    xAxis: { type: 'value', name: '道', nameTextStyle: { color: '#8a94a6' }, splitLine: { lineStyle: { color: '#eef1f7' } }, axisLabel: { color: '#8a94a6' } },
    yAxis: {
      type: 'category',
      data: rowsData.map((row) => row.knowledge_name).reverse(),
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisLabel: { color: '#56637a', fontSize: 11 },
      axisTick: { show: false },
    },
    series: [
      {
        name: '错题数',
        type: 'bar',
        barWidth: 14,
        itemStyle: { borderRadius: [0, 6, 6, 0], color: '#2f6bff' },
        data: rowsData.map((row) => row.count).reverse(),
      },
    ],
  }
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await learningApi.wrongQuestions({
      page: page.value,
      size: size.value,
      knowledge_id: filters.knowledge_id || undefined,
      cause: filters.cause || undefined,
      status: filters.status || undefined,
    })
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '错题本加载失败'
  } finally {
    loading.value = false
  }
}

async function loadStats(): Promise<void> {
  try {
    stats.value = await learningApi.errorStats(session.user?.id ?? '')
  } catch {
    stats.value = null
  }
}

async function loadOptions(): Promise<void> {
  const courseIds = [...new Set((session.user?.classes ?? []).map((cls) => cls.course_id))]
  try {
    const results = await Promise.all(
      courseIds.map((courseId) => courseApi.search({ course_id: courseId, limit: 50 })),
    )
    knowledgeOptions.value = results.flatMap((result) => result.items)
  } catch {
    knowledgeOptions.value = []
  }
}

async function changeCause(row: WrongQuestion, value: unknown): Promise<void> {
  const cause = String(value ?? '') as CauseCode
  if (!cause) return
  try {
    await learningApi.setCause(row.id, cause)
    row.cause = cause
    ElMessage.success('错因已更新')
    await loadStats()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '更新失败')
  }
}

function resetFilters(): void {
  filters.knowledge_id = ''
  filters.cause = ''
  filters.status = ''
}

function openRetry(row: WrongQuestion): void {
  retryTarget.value = row
  retryAnswer.value = []
  retryVisible.value = true
}

function setRetryRadio(value: unknown): void {
  retryAnswer.value = value ? [String(value)] : []
}

function onCheckChange(value: unknown): void {
  retryAnswer.value = Array.isArray(value) ? value.map((item) => String(item)) : []
}

async function submitRetry(): Promise<void> {
  if (!retryTarget.value || retrying.value) return
  const wrongId = retryTarget.value.id
  const retryScope = JSON.stringify([session.user?.id, wrongId])
  if (!retryAnswer.value.length) {
    ElMessage.warning('请先作答再提交')
    return
  }
  retrying.value = true
  try {
    const parts = [...retryAnswer.value]
    const signature = JSON.stringify([...parts].sort())
    const keys = pendingRetries.get(retryScope) ?? new Map<string, string>()
    let key = keys.get(signature)
    if (!key) {
      key = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`
      keys.set(signature, key)
      pendingRetries.set(retryScope, keys)
    }
    const result = await learningApi.retry(wrongId, parts, key)
    keys.delete(signature)
    if (!keys.size) pendingRetries.delete(retryScope)
    if (result.is_correct) {
      ElMessage.success(`订正正确，掌握度 ${percent(result.mastery_change.before)} → ${percent(result.mastery_change.after)}`)
    } else {
      ElMessage.warning('这次还是错的，看一下解析再试一次')
    }
    retryVisible.value = false
    await load()
    await loadStats()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '订正失败')
  } finally {
    retrying.value = false
  }
}

async function showExplanation(id: string): Promise<void> {
  const request = ++explanationRequest
  explanation.value = null
  explanationError.value = ''
  explanationVisible.value = true
  try {
    const result = await learningApi.explanation(id)
    if (request === explanationRequest) explanation.value = result
  } catch (err) {
    if (request === explanationRequest) {
      explanationError.value = err instanceof Error ? err.message : '解析加载失败'
    }
  }
}

watch(
  () => [filters.knowledge_id, filters.cause, filters.status],
  () => {
    page.value = 1
    void load()
  },
)

onMounted(async () => {
  await Promise.all([load(), loadStats(), loadOptions()])
})
</script>

<template>
  <div class="kt-page">
    <PageHeader
      title="错题本"
      subtitle="答错即自动归档。先归类错因，再订正；订正正确会联动更新掌握度并标记为已订正。"
    >
      <template #actions>
        <el-button @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="kt-grid kt-grid--4 wrong-stats">
      <div class="kt-card kt-card--pad mini">
        <span>错题总数</span>
        <strong>{{ stats?.total ?? 0 }}</strong>
      </div>
      <div class="kt-card kt-card--pad mini">
        <span>未订正</span>
        <strong class="is-danger">{{ rows.filter((row) => row.status === 'open').length }}</strong>
      </div>
      <div class="kt-card kt-card--pad mini">
        <span>已订正</span>
        <strong class="is-success">{{ rows.filter((row) => row.status === 'corrected').length }}</strong>
      </div>
      <div class="kt-card kt-card--pad mini">
        <span>涉及知识点</span>
        <strong>{{ stats?.by_knowledge.length ?? 0 }}</strong>
      </div>
    </div>

    <div class="wrong-layout">
      <section class="kt-card kt-card--pad">
        <div class="filters">
          <el-select v-model="filters.knowledge_id" placeholder="全部知识点" clearable class="filters__item">
            <el-option v-for="item in knowledgeOptions" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
          <el-select v-model="filters.cause" placeholder="全部错因" clearable class="filters__item">
            <el-option v-for="item in causeOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="filters.status" placeholder="全部状态" clearable class="filters__item">
            <el-option label="未订正" value="open" />
            <el-option label="已订正" value="corrected" />
          </el-select>
          <el-button @click="resetFilters">重置</el-button>
        </div>

        <AsyncState
          :loading="loading"
          :error="error"
          :empty="!rows.length && !loading"
          empty-text="没有匹配的错题，换个筛选条件试试"
          @retry="load"
        >
          <div class="wrong-list">
            <article v-for="row in rows" :key="row.id" class="wrong-row">
              <div class="wrong-row__main">
                <div class="wrong-row__tags">
                  <QuestionTypeTag :type="row.question.question_type" />
                  <el-tag size="small" effect="plain" type="info">{{ row.knowledge_name }}</el-tag>
                  <el-tag size="small" :type="row.status === 'open' ? 'danger' : 'success'" effect="light">
                    {{ row.status === 'open' ? '未订正' : '已订正' }}
                  </el-tag>
                  <span class="kt-muted wrong-row__time">{{ formatDateTime(row.wrong_at) }}</span>
                </div>
                <p class="wrong-row__stem">{{ row.question.stem }}</p>
                <div class="wrong-row__meta">
                  <MasteryTag :value="row.mastery" show-bar />
                  <span class="kt-muted">重做 {{ row.retry_count }} 次</span>
                </div>
              </div>

              <div class="wrong-row__side">
                <el-select
                  :model-value="row.cause ?? ''"
                  placeholder="未归类"
                  size="small"
                  class="wrong-row__cause"
                  @change="changeCause(row, $event)"
                >
                  <el-option v-for="item in causeOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
                <el-button v-if="!isMockMode" size="small" @click="showExplanation(row.id)">查看解析</el-button>
                <el-button v-if="row.status === 'open'" size="small" type="primary" plain @click="openRetry(row)">订正</el-button>
              </div>
            </article>
          </div>
        </AsyncState>

        <div v-if="total > size" class="wrong-pager">
          <el-pagination
            v-model:current-page="page"
            :page-size="size"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="load"
          />
        </div>
      </section>

      <aside class="wrong-side">
        <div class="kt-card kt-card--pad">
          <EChart :option="causePieOption" :empty="!(stats?.by_cause ?? []).some((item) => item.count)" empty-text="还没有错题数据" height="230px" />
        </div>
        <div class="kt-card kt-card--pad">
          <EChart :option="knowledgeBarOption" :empty="!(stats?.by_knowledge.length)" empty-text="还没有错题数据" height="230px" />
        </div>
      </aside>
    </div>

    <el-dialog v-model="explanationVisible" title="错题解析" width="min(560px, 95vw)">
      <AsyncState :loading="!explanation && !explanationError" :error="explanationError">
        <template v-if="explanation">
          <p v-if="explanation.reference_explanation">{{ explanation.reference_explanation }}</p>
          <p>{{ explanation.text }}</p>
          <p class="kt-muted">{{ explanation.provider === 'cassette' ? '离线回放' : '离线模板' }}</p>
        </template>
      </AsyncState>
    </el-dialog>
    <el-dialog v-model="retryVisible" title="错题订正" width="min(560px, 95vw)" :close-on-click-modal="!retrying" :close-on-press-escape="!retrying" :show-close="!retrying" destroy-on-close>
      <template v-if="retryTarget">
        <div class="retry-head">
          <QuestionTypeTag :type="retryTarget.question.question_type" />
          <span class="kt-muted">{{ retryTarget.knowledge_name }}</span>
          <CauseTag :cause="retryTarget.cause" />
        </div>
        <p class="retry-stem">{{ retryTarget.question.stem }}</p>

        <el-radio-group
          v-if="['single_choice', 'true_false'].includes(retryTarget.question.question_type)"
          :model-value="retryAnswer[0] ?? ''"
          class="retry-options"
          @update:model-value="setRetryRadio"
        >
          <el-radio
            v-for="option in retryTarget.question.question_type === 'true_false'
              ? [{ key: 'true', text: '正确' }, { key: 'false', text: '错误' }]
              : retryTarget.question.options ?? []"
            :key="option.key"
            :value="option.key"
          >
            {{ option.text }}
          </el-radio>
        </el-radio-group>

        <el-checkbox-group
          v-else-if="retryTarget.question.question_type === 'multiple_choice'"
          :model-value="retryAnswer"
          class="retry-options"
          @update:model-value="onCheckChange"
        >
          <el-checkbox
            v-for="option in retryTarget.question.options ?? []"
            :key="option.key"
            :value="option.key"
          >
            {{ option.text }}
          </el-checkbox>
        </el-checkbox-group>

        <el-input
          v-else
          :model-value="retryAnswer[0] ?? ''"
          placeholder="请输入答案"
          @update:model-value="setRetryRadio"
        />
      </template>

      <template #footer>
        <el-button :disabled="retrying" @click="retryVisible = false">取消</el-button>
        <el-button type="primary" :loading="retrying" @click="submitRetry">提交订正</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.wrong-stats {
  margin-bottom: 16px;
}

.mini {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mini span {
  font-size: 12px;
  color: var(--kt-text-muted);
}

.mini strong {
  font-size: 22px;
}

.mini .is-danger {
  color: var(--kt-danger);
}

.mini .is-success {
  color: var(--kt-success);
}

.wrong-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(300px, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1050px) {
  .wrong-layout {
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
  width: 168px;
}

.wrong-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.wrong-row {
  display: flex;
  gap: 14px;
  padding: 14px 16px;
  border: 1px solid var(--kt-border);
  border-radius: 11px;
  background: #fff;
  transition: box-shadow 0.16s ease;
}

.wrong-row:hover {
  box-shadow: var(--kt-shadow-sm);
}

.wrong-row__main {
  flex: 1;
  min-width: 0;
}

.wrong-row__tags {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.wrong-row__time {
  font-size: 11.5px;
}

.wrong-row__stem {
  margin: 10px 0 8px;
  font-size: 13.5px;
  line-height: 1.75;
}

.wrong-row__meta {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 11.5px;
}

.wrong-row__side {
  width: 150px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.wrong-row__cause {
  width: 100%;
}

.wrong-pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.wrong-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.retry-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.retry-stem {
  margin: 14px 0 16px;
  font-size: 15px;
  line-height: 1.85;
}

.retry-options {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: stretch;
}
</style>
