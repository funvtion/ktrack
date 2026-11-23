<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  officialAttemptApi,
  studentPublicationApi,
  type StudentPublicationDetail,
  type StudentPublicationItem,
} from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

interface AnswerState {
  choice?: string
  choices?: string[]
  bool?: boolean
  text?: string
}

interface ParsedOption {
  key: string
  text: string
}

const route = useRoute()
const router = useRouter()
const publicationId = computed(() => String(route.params.id))

const loading = ref(true)
const error = ref('')
const detail = ref<StudentPublicationDetail | null>(null)
const answers = reactive<Record<string, AnswerState>>({})
const submitting = ref(false)

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

function parseOptions(item: StudentPublicationItem): ParsedOption[] {
  const choices = item.options?.choices ?? []
  return choices.map((line, index) => {
    const matched = /^([A-Za-z])[.、)]\s*(.*)$/.exec(line)
    return matched
      ? { key: matched[1].toUpperCase(), text: matched[2] }
      : { key: String.fromCharCode(65 + index), text: line }
  })
}

function answerOf(item: StudentPublicationItem): AnswerState {
  answers[item.item_id] = answers[item.item_id] ?? {}
  return answers[item.item_id]
}

function answeredCount(): number {
  if (!detail.value) return 0
  return detail.value.items.filter((item) => {
    const answer = answers[item.item_id]
    if (!answer) return false
    if (item.question_type === 'single_choice') return Boolean(answer.choice)
    if (item.question_type === 'multiple_choice') return Boolean(answer.choices?.length)
    if (item.question_type === 'true_false') return typeof answer.bool === 'boolean'
    return Boolean(answer.text?.trim())
  }).length
}

const missingCount = computed(() => (detail.value ? detail.value.items.length - answeredCount() : 0))

function buildAnswers(): { item_id: string; answer: Record<string, unknown> }[] {
  if (!detail.value) return []
  const result: { item_id: string; answer: Record<string, unknown> }[] = []
  detail.value.items.forEach((item) => {
    const answer = answers[item.item_id]
    if (!answer) return
    if (item.question_type === 'single_choice' && answer.choice) {
      result.push({ item_id: item.item_id, answer: { choice: answer.choice } })
    } else if (item.question_type === 'multiple_choice' && answer.choices?.length) {
      result.push({ item_id: item.item_id, answer: { choices: answer.choices } })
    } else if (item.question_type === 'true_false' && typeof answer.bool === 'boolean') {
      result.push({ item_id: item.item_id, answer: { answer: answer.bool } })
    } else if (item.question_type === 'fill_blank' && answer.text?.trim()) {
      result.push({ item_id: item.item_id, answer: { text: answer.text.trim() } })
    }
  })
  return result
}

function idempotencyKey(): string {
  const storageKey = `ktrack.m4.idem.${publicationId.value}`
  const existing = localStorage.getItem(storageKey)
  if (existing) return existing
  const created = typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `m4-${Date.now()}-${Math.random().toString(36).slice(2)}`
  localStorage.setItem(storageKey, created)
  return created
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    detail.value = await studentPublicationApi.detail(publicationId.value)
    detail.value.items.forEach((item) => {
      answers[item.item_id] = {}
    })
  } catch (err) {
    error.value = err instanceof Error ? err.message : '试卷加载失败'
  } finally {
    loading.value = false
  }
}

async function submit(): Promise<void> {
  if (!detail.value || submitting.value) return
  if (!detail.value.can_submit) {
    ElMessage.error('当前不在目标班级，不能提交')
    return
  }
  const hint = missingCount.value
    ? `还有 ${missingCount.value} 题未作答，漏答按未作答处理且不产生 BKT 观测。确认提交？提交后不可修改。`
    : '确认提交本次正式作答？提交后不可修改，每个发布版本只有一次机会。'
  try {
    await ElMessageBox.confirm(hint, '正式提交', {
      type: missingCount.value ? 'warning' : 'info',
      confirmButtonText: '提交',
    })
  } catch {
    return
  }
  submitting.value = true
  try {
    const result = await officialAttemptApi.submit({
      publication_id: publicationId.value,
      idempotency_key: idempotencyKey(),
      answers: buildAnswers(),
    })
    localStorage.removeItem(`ktrack.m4.idem.${publicationId.value}`)
    ElMessage.success('提交成功')
    await router.replace(`/student/official-result/${result.attempt_id}`)
  } catch (err) {
    showError(err, '提交失败')
  } finally {
    submitting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader
      :title="detail?.title ?? '正式作答'"
      :subtitle="detail ? `v${detail.version_no} · ${detail.question_count} 题 · 满分 ${detail.total_score} · 已作答 ${answeredCount()}/${detail.question_count}` : ''"
      back
    >
      <template #actions>
        <el-button @click="router.push('/student/publications')">返回列表</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <template v-if="detail">
        <el-alert
          v-if="detail.submitted"
          class="banner"
          type="success"
          :closable="false"
          show-icon
          title="该发布版本已正式提交，不能再次作答；请到正式历史查看结果。"
        />
        <el-alert
          v-else-if="!detail.can_submit"
          class="banner"
          type="error"
          :closable="false"
          show-icon
          title="你已不在该发布版本的目标班级，不能提交；既有成绩仍可查看。"
        />
        <el-alert
          v-else
          class="banner"
          type="info"
          :closable="false"
          show-icon
          title="提交前不显示标准答案；提交后按发布快照展示答案与解析。"
        />

        <div class="question-list">
          <article v-for="(item, index) in detail.items" :key="item.item_id" class="question kt-card">
            <div class="question__head">
              <span class="question__index">{{ index + 1 }}</span>
              <span class="question__type">{{ item.question_type }}</span>
              <span class="question__score kt-muted">{{ item.score }} 分</span>
            </div>
            <p class="question__stem">{{ item.stem }}</p>

            <el-radio-group
              v-if="item.question_type === 'single_choice'"
              :model-value="answerOf(item).choice"
              class="options"
              @update:model-value="(value: string | number | boolean | undefined) => { answerOf(item).choice = String(value ?? '') }"
            >
              <el-radio v-for="option in parseOptions(item)" :key="option.key" :value="option.key" class="option">
                <span class="option__key">{{ option.key }}</span>{{ option.text }}
              </el-radio>
            </el-radio-group>

            <el-checkbox-group
              v-else-if="item.question_type === 'multiple_choice'"
              :model-value="answerOf(item).choices ?? []"
              class="options"
              @update:model-value="(value: (string | number | boolean)[]) => { answerOf(item).choices = value.map(String) }"
            >
              <el-checkbox v-for="option in parseOptions(item)" :key="option.key" :value="option.key" class="option">
                <span class="option__key">{{ option.key }}</span>{{ option.text }}
              </el-checkbox>
            </el-checkbox-group>

            <el-radio-group
              v-else-if="item.question_type === 'true_false'"
              class="options"
              :model-value="answerOf(item).bool === undefined ? '' : String(answerOf(item).bool)"
              @update:model-value="(value: string | number | boolean | undefined) => { answerOf(item).bool = value === 'true' }"
            >
              <el-radio value="true">正确</el-radio>
              <el-radio value="false">错误</el-radio>
            </el-radio-group>

            <el-input
              v-else
              v-model="answerOf(item).text"
              type="textarea"
              :rows="2"
              placeholder="填写答案（首尾空白会被去除，区分大小写）"
            />
          </article>
        </div>

        <div class="submit-bar kt-card">
          <span>已作答 {{ answeredCount() }}/{{ detail.question_count }}<template v-if="missingCount"> · 漏答 {{ missingCount }} 题</template></span>
          <el-button type="primary" :loading="submitting" :disabled="detail.submitted || !detail.can_submit" @click="submit">
            正式提交
          </el-button>
        </div>
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.banner {
  margin-bottom: 12px;
}
.question-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 90px;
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
.question__type {
  font-size: 11.5px;
  color: var(--kt-text-muted);
  background: #f2f5fa;
  padding: 1px 7px;
  border-radius: 5px;
}
.question__score {
  margin-left: auto;
  font-size: 12px;
}
.question__stem {
  margin: 10px 0 12px;
  font-size: 14px;
  line-height: 1.8;
  white-space: pre-wrap;
}
.options {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.option {
  height: auto;
  padding: 6px 0;
  white-space: normal;
  align-items: flex-start;
}
.option__key {
  display: inline-block;
  min-width: 20px;
  font-weight: 600;
  color: var(--kt-primary);
}
.submit-bar {
  position: fixed;
  left: 50%;
  bottom: 18px;
  transform: translateX(-50%);
  width: min(720px, calc(100% - 40px));
  padding: 12px 18px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  box-shadow: 0 8px 30px rgba(21, 41, 81, 0.16);
  z-index: 20;
}
</style>
