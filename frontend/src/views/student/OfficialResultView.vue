<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { officialAttemptApi, type OfficialAttemptResult } from '@/api'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const route = useRoute()
const router = useRouter()
const loading = ref(true)
const error = ref('')
const result = ref<OfficialAttemptResult | null>(null)

function statusLabel(status: string): string {
  return status === 'correct' ? '正确' : status === 'unanswered' ? '未作答' : '错误'
}

function statusTag(status: string): 'success' | 'info' | 'danger' {
  return status === 'correct' ? 'success' : status === 'unanswered' ? 'info' : 'danger'
}

function formatAnswer(answer: Record<string, unknown> | null | undefined, empty: string): string {
  if (!answer) return empty
  if (typeof answer.text === 'string') return answer.text.trim() ? answer.text : empty
  if (typeof answer.choice === 'string') return answer.choice || empty
  if (Array.isArray(answer.choices)) {
    const choices = answer.choices.filter((choice) => typeof choice === 'string' && choice.trim())
    return choices.join('、') || empty
  }
  if (typeof answer.answer === 'boolean') return answer.answer ? '正确' : '错误'
  return empty
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    result.value = await officialAttemptApi.result(String(route.params.id))
  } catch (err) {
    error.value = err instanceof Error ? err.message : '成绩加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader
      title="正式作答结果"
      :subtitle="result ? `${result.title ?? '发布试卷'} · 提交于 ${result.submitted_at}` : '按发布快照展示答案、正误与得分'"
      back
    >
      <template #actions>
        <el-button @click="router.push('/student/official-history')">正式历史</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <template v-if="result">
        <div class="summary kt-card">
          <div><span>总分</span><strong>{{ result.total_score }}</strong></div>
          <div><span>发布版本</span><strong class="kt-mono">{{ result.publication_id.slice(0, 8) }}…</strong></div>
          <div><span>提交时间</span><strong>{{ result.submitted_at }}</strong></div>
        </div>

        <div class="question-list">
          <article v-for="item in result.items" :key="item.item_id" class="question kt-card">
            <div class="question__head">
              <span class="question__index">{{ item.position }}</span>
              <el-tag size="small" :type="statusTag(item.status)">{{ statusLabel(item.status) }}</el-tag>
              <span class="question__score">{{ item.score }} / {{ item.max_score ?? item.score }} 分</span>
            </div>
            <p v-if="item.stem" class="question__stem">{{ item.stem }}</p>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="你的答案">
                <span class="question__answer">{{ formatAnswer(item.answer, '未作答') }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="标准答案">
                <span class="question__answer">{{ formatAnswer(item.correct_answer, '—') }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="解析">
                {{ item.explanation || '暂无解析' }}
              </el-descriptions-item>
            </el-descriptions>
          </article>
        </div>
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.summary {
  display: flex;
  gap: 24px;
  padding: 16px 20px;
  margin-bottom: 14px;
}
.summary div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.summary span {
  font-size: 11.5px;
  color: var(--kt-text-muted);
}
.summary strong {
  font-size: 18px;
}
.question-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.question {
  padding: 16px 18px;
}
.question__head {
  display: flex;
  align-items: center;
  gap: 10px;
}
.question__index {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--kt-primary);
  color: #fff;
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.question__score {
  margin-left: auto;
  font-size: 12.5px;
  color: var(--kt-text-secondary);
}
.question__stem {
  margin: 10px 0 12px;
  font-size: 14px;
  line-height: 1.8;
  white-space: pre-wrap;
}
.question__answer {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
