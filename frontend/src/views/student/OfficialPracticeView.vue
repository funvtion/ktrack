<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  officialAttemptApi,
  studentPublicationApi,
  type StudentPublicationDetail,
  type StudentPublicationItem,
} from '@/api'
import { useSessionStore } from '@/stores/session'
import { findAttemptByPublication } from '@/utils/attemptLookup'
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
  raw: string
  key: string
  text: string
}

const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const publicationId = computed(() => String(route.params.id))
const accountId = computed(() => session.user?.id ?? '')
const storagePrefix = computed(() => `ktrack.m4.${accountId.value}.${publicationId.value}`)
const draftKey = computed(() => `${storagePrefix.value}.draft`)
const idemKey = computed(() => `${storagePrefix.value}.idem`)
const payloadKey = computed(() => `${storagePrefix.value}.payload`)

const loading = ref(true)
const error = ref('')
const detail = ref<StudentPublicationDetail | null>(null)
const answers = reactive<Record<string, AnswerState>>({})
const submitting = ref(false)
const hasPendingKey = ref(false)
const resultLoading = ref(false)
let loadGeneration = 0
let submitGeneration = 0
let resultGeneration = 0

function currentScope(): string {
  return `${accountId.value}:${publicationId.value}`
}

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

function parseOptions(item: StudentPublicationItem): ParsedOption[] {
  const choices = item.options?.choices ?? []
  return choices.map((line, index) => {
    const matched = /^([A-Za-z])[.、)]\s*(.*)$/.exec(line)
    return matched
      ? { raw: line, key: matched[1].toUpperCase(), text: matched[2] }
      : { raw: line, key: String.fromCharCode(65 + index), text: line }
  })
}

function normalizeChoice(item: StudentPublicationItem, value: string): string {
  const options = parseOptions(item)
  if (options.some((option) => option.raw === value)) return value
  return options.find((option) => option.key === value)?.raw ?? value
}

function hasAnswer(answer: AnswerState | undefined): boolean {
  if (!answer) return false
  return Boolean(answer.choice) ||
    Boolean(answer.choices?.length) ||
    typeof answer.bool === 'boolean' ||
    Boolean(answer.text?.trim())
}

function persistDraft(force = false): void {
  if (!detail.value || detail.value.submitted || !accountId.value) return
  const saved: Record<string, AnswerState> = {}
  detail.value.items.forEach((item) => {
    const answer = answers[item.item_id]
    if (hasAnswer(answer)) saved[item.item_id] = answer
  })
  const hasSaved = Object.keys(saved).length > 0
  const hasExistingDraft = localStorage.getItem(draftKey.value) !== null
  // 全卷漏答也是合法提交：只在提交时强制落一个 {} 草稿；
  // 普通空页面不要凭空创建草稿，否则无法区分“答案丢失”和“本来就没答”。
  if (!hasSaved && !force && !hasExistingDraft) return
  localStorage.setItem(draftKey.value, JSON.stringify(saved))
}

function restoreDraft(): void {
  if (!detail.value || !accountId.value) return
  const raw = localStorage.getItem(draftKey.value)
  let hasDraft = raw !== null
  if (raw !== null) {
    try {
      const saved = JSON.parse(raw) as Record<string, AnswerState>
      detail.value.items.forEach((item) => {
        const answer = saved[item.item_id]
        if (!answer) return
        if (item.question_type === 'single_choice' && answer.choice) {
          answer.choice = normalizeChoice(item, answer.choice)
        } else if (item.question_type === 'multiple_choice' && Array.isArray(answer.choices)) {
          answer.choices = answer.choices.map((choice) => normalizeChoice(item, choice))
        }
        answers[item.item_id] = answer
      })
    } catch {
      localStorage.removeItem(draftKey.value)
      hasDraft = false
    }
  }
  // 只要存在草稿（包括 {}），同键重试就仍是原载荷；没有草稿才是答案已丢失。
  hasPendingKey.value = Boolean(localStorage.getItem(idemKey.value)) && !hasDraft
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

function canonicalAnswer(answer: Record<string, unknown>): Record<string, unknown> {
  if ('choice' in answer) return { choice: String(answer.choice) }
  if ('choices' in answer) {
    const choices = Array.isArray(answer.choices) ? answer.choices.map(String) : []
    return { choices: [...choices].sort() }
  }
  if ('answer' in answer) return { answer: Boolean(answer.answer) }
  return { text: String(answer.text ?? '').trim() }
}

function payloadFingerprint(payload: { item_id: string; answer: Record<string, unknown> }[]): string {
  const normalized = payload
    .map((item) => ({ item_id: item.item_id, answer: canonicalAnswer(item.answer) }))
    .sort((left, right) => left.item_id.localeCompare(right.item_id))
  return JSON.stringify({ publication_id: publicationId.value, answers: normalized })
}

function getOrCreateIdempotencyKey(fingerprint: string): string {
  let key = localStorage.getItem(idemKey.value)
  const storedFingerprint = localStorage.getItem(payloadKey.value)
  // 旧版本可能只留下幂等键、没有载荷指纹；无法证明同载荷，按新提交换键。
  if (key && !storedFingerprint) {
    localStorage.removeItem(idemKey.value)
    key = null
  }
  // 同一幂等键只能绑定第一次提交的载荷；答案变化后必须换新键，
  // 否则响应丢失后编辑答案会变成“同键异请求”。
  if (key && storedFingerprint && storedFingerprint !== fingerprint) {
    localStorage.removeItem(idemKey.value)
    localStorage.removeItem(payloadKey.value)
    key = null
  }
  if (!key) {
    key = typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : `m4-${Date.now()}-${Math.random().toString(36).slice(2)}`
    localStorage.setItem(idemKey.value, key)
  }
  if (!localStorage.getItem(payloadKey.value)) {
    localStorage.setItem(payloadKey.value, fingerprint)
  }
  return key
}

async function load(): Promise<void> {
  const generation = ++loadGeneration
  const scope = currentScope()
  loading.value = true
  error.value = ''
  if (!session.user?.id) {
    error.value = '登录状态已失效，请重新登录'
    loading.value = false
    return
  }
  // 切换账号时先清除上一个账号的界面与草稿，再加载本账号数据。
  detail.value = null
  hasPendingKey.value = false
  Object.keys(answers).forEach((key) => delete answers[key])
  try {
    const data = await studentPublicationApi.detail(publicationId.value)
    if (generation !== loadGeneration || scope !== currentScope()) return
    detail.value = data
    detail.value.items.forEach((item) => {
      answers[item.item_id] = {}
    })
    restoreDraft()
  } catch (err) {
    if (generation !== loadGeneration || scope !== currentScope()) return
    error.value = err instanceof Error ? err.message : '试卷加载失败'
  } finally {
    if (generation === loadGeneration) loading.value = false
  }
}

async function openExistingResult(): Promise<void> {
  const userId = session.user?.id
  if (!userId) return
  const generation = ++resultGeneration
  const scope = currentScope()
  resultLoading.value = true
  try {
    const attempt = await findAttemptByPublication(
      (page, size) => officialAttemptApi.history(userId, page, size),
      publicationId.value,
      () => generation === resultGeneration && scope === currentScope() && session.user?.id === userId,
    )
    if (generation !== resultGeneration || scope !== currentScope() || session.user?.id !== userId) return
    if (!attempt) {
      ElMessage.info('已分页查询全部正式历史，未找到该发布版本的成绩；请稍后重试')
      return
    }
    await router.replace(`/student/official-result/${attempt.attempt_id}`)
  } catch (err) {
    if (generation !== resultGeneration || scope !== currentScope()) return
    showError(err, '成绩查询失败')
  } finally {
    if (generation === resultGeneration) resultLoading.value = false
  }
}

async function submit(): Promise<void> {
  if (!detail.value || submitting.value) return
  if (!detail.value.can_submit) {
    ElMessage.error('当前不在目标班级，不能提交')
    return
  }
  if (hasPendingKey.value) {
    ElMessage.error('上次提交结果未知，已停止用空答案重试；请先查找结果')
    return
  }
  const generation = ++submitGeneration
  const scope = currentScope()
  const keys = {
    draft: draftKey.value,
    idem: idemKey.value,
    payload: payloadKey.value,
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
  // 确认框打开期间可能切换账号/发布；切换后不得继续使用旧操作提交。
  if (
    generation !== submitGeneration ||
    scope !== currentScope() ||
    !detail.value ||
    detail.value.submitted
  ) {
    return
  }
  submitting.value = true
  const payloadAnswers = buildAnswers()
  const fingerprint = payloadFingerprint(payloadAnswers)
  const key = getOrCreateIdempotencyKey(fingerprint)
  // 全卷漏答时也要留下 {} 草稿，保证刷新后同键重试仍是同一载荷。
  persistDraft(true)
  try {
    const result = await officialAttemptApi.submit({
      publication_id: publicationId.value,
      idempotency_key: key,
      answers: payloadAnswers,
    })
    // 旧请求晚到：不能清掉新账号/新发布的草稿，也不能跳转新账号页面。
    if (generation !== submitGeneration || scope !== currentScope()) return
    localStorage.removeItem(keys.idem)
    localStorage.removeItem(keys.payload)
    localStorage.removeItem(keys.draft)
    hasPendingKey.value = false
    ElMessage.success('提交成功')
    await router.replace(`/student/official-result/${result.attempt_id}`)
  } catch (err) {
    if (generation !== submitGeneration || scope !== currentScope()) return
    const m2 = m2ErrorOf(err)
    if (m2?.code === 'publication_already_submitted') {
      ElMessage.warning('该发布版本已有正式提交，正在查找本次结果')
      await openExistingResult()
      return
    }
    showError(err, '提交失败；答案已保留，可直接重试同一幂等键')
  } finally {
    if (generation === submitGeneration) submitting.value = false
  }
}

watch(answers, () => persistDraft(), { deep: true })
watch([accountId, publicationId], () => {
  submitGeneration += 1
  resultGeneration += 1
  submitting.value = false
  resultLoading.value = false
  void load()
}, { flush: 'sync' })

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
          title="该发布版本已正式提交，不能再次作答；可查找本次结果或到正式历史查看。"
        >
          <el-button type="primary" link :loading="resultLoading" @click="openExistingResult">查找本次结果</el-button>
        </el-alert>
        <el-alert
          v-else-if="detail.ended_at"
          class="banner"
          type="info"
          :closable="false"
          show-icon
          title="本次正式作答已结束。完成其他正在作答的试卷后即可使用学习助手。"
        />
        <el-alert
          v-else-if="hasPendingKey"
          class="banner"
          type="warning"
          :closable="false"
          show-icon
          title="上次提交结果未知：本地还保留同一幂等键，但答案已丢失。为避免同键异请求，已停止空答案重试。"
        >
          <el-button type="primary" link :loading="resultLoading" @click="openExistingResult">查找本次结果</el-button>
          <span class="recovery-hint">若确认未提交，请清理本地幂等键后重新作答（需教师/管理员协助）。</span>
        </el-alert>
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
          title="正式作答期间暂停学习助手。退出页面仍保留作答状态。"
        />

        <div v-if="!detail.ended_at" class="question-list">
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
              <el-radio v-for="option in parseOptions(item)" :key="option.raw" :value="option.raw" class="option">
                <span class="option__key">{{ option.key }}</span>{{ option.text }}
              </el-radio>
            </el-radio-group>

            <el-checkbox-group
              v-else-if="item.question_type === 'multiple_choice'"
              :model-value="answerOf(item).choices ?? []"
              class="options"
              @update:model-value="(value: (string | number | boolean)[]) => { answerOf(item).choices = value.map(String) }"
            >
              <el-checkbox v-for="option in parseOptions(item)" :key="option.raw" :value="option.raw" class="option">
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
          <el-button type="primary" :loading="submitting" :disabled="detail.submitted || !detail.can_submit || hasPendingKey" @click="submit">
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
.recovery-hint {
  margin-left: 8px;
  font-size: 12px;
  color: var(--kt-text-muted);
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
