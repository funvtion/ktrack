<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { attemptApi, type AttemptItemResult, type AttemptResult } from '@/api'
import { formatDateTime, percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'

const route = useRoute()
const router = useRouter()

const result = ref<AttemptResult | null>(null)
const loading = ref(true)
const error = ref('')

const correctCount = computed(() => result.value?.items.filter((item) => item.is_correct).length ?? 0)
const totalCount = computed(() => result.value?.items.length ?? 0)

function formatAnswer(item: AttemptItemResult): string {
  const answer = item.correct_answer ?? {}
  if (Array.isArray(answer.keys)) return (answer.keys as string[]).join('、')
  if (typeof answer.key === 'string') return answer.key
  if (typeof answer.value === 'boolean') return answer.value ? '正确' : '错误'
  if (typeof answer.text === 'string') return answer.text
  return '—'
}

function deltaText(before: number, after: number): string {
  const delta = Number(((after - before) * 100).toFixed(1))
  return `${delta >= 0 ? '+' : ''}${delta}%`
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    result.value = await attemptApi.result(String(route.params.id))
  } catch (err) {
    error.value = err instanceof Error ? err.message : '判分结果加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="判分结果" :subtitle="result ? `${result.test_title} · ${formatDateTime(result.submitted_at)}` : ''" back>
      <template #actions>
        <el-button @click="router.push('/my-analytics')">查看学情</el-button>
        <el-button type="primary" @click="router.push('/wrong-book')">去错题本</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <template v-if="result">
        <div class="result-hero kt-card">
          <div class="result-hero__score">
            <span class="result-hero__value">{{ result.score }}</span>
            <span class="result-hero__total">/ {{ result.total_score }} 分</span>
          </div>
          <div class="result-hero__meta">
            <h2>{{ result.accuracy >= 0.8 ? '发挥不错，继续保持' : result.accuracy >= 0.6 ? '基本掌握，仍有提升空间' : '这次暴露了不少薄弱点，先看错题' }}</h2>
            <p>
              答对 <strong>{{ correctCount }}</strong> / {{ totalCount }} 题 · 正确率
              <strong>{{ percent(result.accuracy, 1) }}</strong> ·
              本次自动归档错题 <strong>{{ result.wrong_created }}</strong> 道
            </p>
            <div class="result-hero__badges">
              <el-tag size="small" type="info" effect="plain">
                幂等提交：{{ result.attempt_id }}
              </el-tag>
            </div>
          </div>
        </div>

        <div class="kt-grid kt-grid--3 result-stats">
          <StatCard label="得分" :value="result.score" :unit="`/ ${result.total_score}`" tone="primary" />
          <StatCard label="正确率" :value="percent(result.accuracy, 1)" tone="success" />
          <StatCard label="掌握度变化" :value="result.mastery_changes.length" unit="个知识点" tone="warning" />
        </div>

        <section class="kt-card kt-card--pad result-section">
          <div class="kt-section-title">掌握度变化（BKT 更新后）</div>
          <el-empty v-if="!result.mastery_changes.length" description="本次作答没有触发知识点更新" :image-size="70" />
          <div v-else class="mastery-grid">
            <div v-for="change in result.mastery_changes" :key="change.knowledge_id" class="mastery-card">
              <div class="mastery-card__head">
                <strong>{{ change.knowledge_name }}</strong>
                <MasteryTag :value="change.after" />
              </div>
              <div class="mastery-card__flow">
                <span class="mastery-card__before">{{ percent(change.before) }}</span>
                <el-icon><Right /></el-icon>
                <span class="mastery-card__after">{{ percent(change.after) }}</span>
                <span
                  class="mastery-card__delta"
                  :class="change.after >= change.before ? 'is-up' : 'is-down'"
                >
                  {{ deltaText(change.before, change.after) }}
                </span>
              </div>
              <div class="mastery-card__track">
                <div class="mastery-card__bar" :style="{ width: `${change.after * 100}%` }" />
              </div>
            </div>
          </div>
        </section>

        <section class="kt-card kt-card--pad result-section">
          <div class="kt-section-title">逐题结果</div>
          <div class="items">
            <div
              v-for="(item, index) in result.items"
              :key="item.question_id"
              class="item"
              :class="item.is_correct ? 'item--ok' : 'item--bad'"
            >
              <div class="item__index">{{ index + 1 }}</div>
              <div class="item__body">
                <p class="item__stem">{{ item.stem }}</p>
                <p class="item__answer">
                  正确答案：<span class="kt-mono">{{ formatAnswer(item) }}</span>
                  <span class="item__score">得分 {{ item.score }}</span>
                </p>
              </div>
              <el-tag :type="item.is_correct ? 'success' : 'danger'" effect="light" size="small">
                {{ item.is_correct ? '正确' : '错误' }}
              </el-tag>
            </div>
          </div>
        </section>
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.result-hero {
  display: flex;
  align-items: center;
  gap: 28px;
  padding: 24px 28px;
  margin-bottom: 16px;
  background: linear-gradient(120deg, #f4f8ff 0%, #ffffff 55%);
}

.result-hero__score {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding-right: 28px;
  border-right: 1px solid var(--kt-border);
}

.result-hero__value {
  font-size: 52px;
  font-weight: 750;
  line-height: 1;
  color: var(--kt-primary);
  font-variant-numeric: tabular-nums;
}

.result-hero__total {
  font-size: 14px;
  color: var(--kt-text-muted);
}

.result-hero__meta h2 {
  font-size: 17px;
}

.result-hero__meta p {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--kt-text-secondary);
}

.result-hero__badges {
  margin-top: 10px;
}

.result-stats {
  margin-bottom: 16px;
}

.result-section {
  margin-bottom: 16px;
}

.mastery-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
}

.mastery-card {
  padding: 14px 16px;
  border: 1px solid var(--kt-border);
  border-radius: 11px;
  background: #fbfcfe;
}

.mastery-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13.5px;
}

.mastery-card__flow {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 8px;
  font-size: 13px;
  color: var(--kt-text-secondary);
}

.mastery-card__before {
  color: var(--kt-text-muted);
  text-decoration: line-through;
}

.mastery-card__after {
  font-weight: 700;
  color: var(--kt-text);
}

.mastery-card__delta {
  margin-left: auto;
  font-size: 12px;
  font-weight: 600;
}

.mastery-card__delta.is-up {
  color: var(--kt-success);
}

.mastery-card__delta.is-down {
  color: var(--kt-danger);
}

.mastery-card__track {
  height: 5px;
  border-radius: 99px;
  background: #eef1f7;
  overflow: hidden;
}

.mastery-card__bar {
  height: 100%;
  border-radius: 99px;
  background: linear-gradient(90deg, var(--kt-primary), var(--kt-accent));
}

.items {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  background: #fff;
}

.item--bad {
  background: #fffafa;
  border-color: #f6dddd;
}

.item__index {
  width: 24px;
  height: 24px;
  flex-shrink: 0;
  border-radius: 7px;
  display: grid;
  place-items: center;
  font-size: 12px;
  background: #f2f5fa;
  color: var(--kt-text-secondary);
}

.item__body {
  flex: 1;
  min-width: 0;
}

.item__stem {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
}

.item__answer {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--kt-text-muted);
}

.item__score {
  margin-left: 12px;
}
</style>
