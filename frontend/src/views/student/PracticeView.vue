<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { attemptApi, questionApi, type PaperDetail, type PaperQuestion } from '@/api'
import { questionTypeLabel } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const route = useRoute()
const router = useRouter()
const testId = computed(() => String(route.params.testId))

const paper = ref<PaperDetail | null>(null)
const loading = ref(true)
const error = ref('')
const submitting = ref(false)
const submitted = ref(false)
const current = ref(0)

/** 单选/判断/填空用单值，多选用数组；统一存成 string[] 便于提交 */
const answers = reactive<Record<string, string[]>>({})
const draftKey = computed(() => `ktrack.draft.${testId.value}`)
const idemKey = computed(() => `ktrack.idem.${testId.value}`)

const elapsed = ref(0)
let timer: number | undefined

const questions = computed<PaperQuestion[]>(() => paper.value?.questions ?? [])
const active = computed<PaperQuestion | null>(() => questions.value[current.value] ?? null)
const answeredCount = computed(
  () => questions.value.filter((item) => (answers[item.question.id]?.length ?? 0) > 0).length,
)
const progress = computed(() =>
  questions.value.length ? Math.round((answeredCount.value / questions.value.length) * 100) : 0,
)

function radioValue(id: string): string {
  return answers[id]?.[0] ?? ''
}

function setRadio(id: string, value: string): void {
  answers[id] = value ? [value] : []
}

function onRadioChange(value: unknown): void {
  const id = active.value?.question.id
  if (!id) return
  setRadio(id, String(value))
}

function onCheckChange(value: unknown): void {
  const id = active.value?.question.id
  if (!id) return
  answers[id] = Array.isArray(value) ? value.map((item) => String(item)) : []
}

function optionLabel(question: PaperQuestion | null): { key: string; text: string }[] {
  if (!question) return []
  if (question.question.options?.length) return question.question.options
  if (question.question.question_type === 'true_false') {
    return [
      { key: 'true', text: '正确' },
      { key: 'false', text: '错误' },
    ]
  }
  return []
}

function go(index: number): void {
  if (index < 0 || index >= questions.value.length) return
  current.value = index
}

function persistDraft(): void {
  sessionStorage.setItem(
    draftKey.value,
    JSON.stringify({ answers, current: current.value, at: Date.now() }),
  )
}

function restoreDraft(): void {
  const raw = sessionStorage.getItem(draftKey.value)
  if (!raw) return
  try {
    const parsed = JSON.parse(raw) as { answers: Record<string, string[]>; current: number }
    Object.entries(parsed.answers ?? {}).forEach(([key, value]) => {
      answers[key] = Array.isArray(value) ? value : []
    })
    current.value = Math.min(Math.max(0, parsed.current ?? 0), Math.max(0, questions.value.length - 1))
    ElMessage.info('已恢复上次未提交的作答草稿')
  } catch {
    sessionStorage.removeItem(draftKey.value)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const detail = await questionApi.paper(testId.value)
    paper.value = detail
    detail.questions.forEach((item) => {
      answers[item.question.id] = answers[item.question.id] ?? []
    })
    restoreDraft()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '试卷加载失败'
  } finally {
    loading.value = false
  }
}

function ensureIdempotencyKey(): string {
  const existing = sessionStorage.getItem(idemKey.value)
  if (existing) return existing
  const key =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`
  sessionStorage.setItem(idemKey.value, key)
  return key
}

async function submit(): Promise<void> {
  if (submitting.value || submitted.value || !paper.value) return

  const unanswered = questions.value.length - answeredCount.value
  const hint = unanswered
    ? `还有 ${unanswered} 题未作答，未作答按答错计分。仍要提交吗？`
    : '提交后将立即判分并更新掌握度，提交后不可修改。'
  try {
    await ElMessageBox.confirm(hint, '确认提交', {
      confirmButtonText: '提交',
      cancelButtonText: '再检查一下',
      type: unanswered ? 'warning' : 'info',
    })
  } catch {
    return
  }

  submitting.value = true
  try {
    const result = await attemptApi.submit({
      test_id: testId.value,
      idempotency_key: ensureIdempotencyKey(),
      items: questions.value.map((item) => ({
        question_id: item.question.id,
        answer: answers[item.question.id] ?? [],
      })),
    })
    submitted.value = true
    sessionStorage.removeItem(draftKey.value)
    sessionStorage.removeItem(idemKey.value)
    ElMessage.success('提交成功，正在跳转判分结果')
    await router.replace(`/attempts/${result.attempt_id}/result`)
  } catch (err) {
    // 幂等键保留：用户重试时会命中服务端首次结果，不会重复计分
    ElMessage.error(err instanceof Error ? err.message : '提交失败，请重试')
  } finally {
    submitting.value = false
  }
}

function beforeUnload(event: BeforeUnloadEvent): void {
  if (submitted.value || !answeredCount.value) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(async () => {
  if (submitted.value || !answeredCount.value) return true
  try {
    await ElMessageBox.confirm('离开后未提交的作答会保留为草稿，下次进入可恢复。确认离开？', '离开作答页', {
      confirmButtonText: '离开',
      cancelButtonText: '继续作答',
    })
    return true
  } catch {
    return false
  }
})

watch([answers, current], persistDraft, { deep: true })
watch(paper, () => {
  if (!questions.value.length) return
  timer = window.setInterval(() => {
    elapsed.value += 1
  }, 1000)
})

onMounted(load)
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  if (timer) window.clearInterval(timer)
})

const elapsedText = computed(() => {
  const minutes = Math.floor(elapsed.value / 60)
  const seconds = elapsed.value % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
})
</script>

<template>
  <div class="kt-page practice">
    <PageHeader
      :title="paper?.title ?? '在线作答'"
      :subtitle="paper ? `${paper.question_count} 题 · 满分 ${paper.total_score} 分 · 已作答 ${answeredCount}/${questions.length}` : ''"
      back
    >
      <template #actions>
        <el-tag effect="plain" type="info">用时 {{ elapsedText }}</el-tag>
        <el-button type="primary" :loading="submitting" @click="submit">提交试卷</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <div v-if="active" class="practice__grid">
        <section class="kt-card kt-card--pad question-card">
          <div class="question-card__head">
            <span class="question-card__index">第 {{ current + 1 }} 题 / 共 {{ questions.length }} 题</span>
            <div class="question-card__tags">
              <QuestionTypeTag :type="active.question.question_type" />
              <el-tag size="small" effect="plain" type="info">难度 {{ active.question.difficulty }}/5</el-tag>
              <el-tag size="small" effect="plain">{{ active.score }} 分</el-tag>
            </div>
          </div>

          <p class="question-card__stem">{{ active.question.stem }}</p>

          <!-- 单选 -->
          <el-radio-group
            v-if="active.question.question_type === 'single_choice'"
            :model-value="radioValue(active.question.id)"
            class="option-group"
            @update:model-value="onRadioChange"
          >
            <el-radio v-for="option in optionLabel(active)" :key="option.key" :value="option.key" class="option">
              <span class="option__key">{{ option.key }}</span>
              <span>{{ option.text }}</span>
            </el-radio>
          </el-radio-group>

          <!-- 多选 -->
          <el-checkbox-group
            v-else-if="active.question.question_type === 'multiple_choice'"
            :model-value="answers[active.question.id] ?? []"
            class="option-group"
            @update:model-value="onCheckChange"
          >
            <el-checkbox v-for="option in optionLabel(active)" :key="option.key" :value="option.key" class="option">
              <span class="option__key">{{ option.key }}</span>
              <span>{{ option.text }}</span>
            </el-checkbox>
          </el-checkbox-group>

          <!-- 判断 -->
          <el-radio-group
            v-else-if="active.question.question_type === 'true_false'"
            :model-value="radioValue(active.question.id)"
            class="option-group"
            @update:model-value="onRadioChange"
          >
            <el-radio value="true" class="option">正确</el-radio>
            <el-radio value="false" class="option">错误</el-radio>
          </el-radio-group>

          <!-- 填空 -->
          <el-input
            v-else
            :model-value="radioValue(active.question.id)"
            size="large"
            placeholder="请输入答案"
            class="fill-input"
            @update:model-value="onRadioChange"
          />

          <div class="question-card__foot">
            <el-button :disabled="current === 0" @click="go(current - 1)">
              <el-icon><ArrowLeft /></el-icon>上一题
            </el-button>
            <span class="kt-muted">{{ questionTypeLabel[active.question.question_type] }} · 知识点：{{ active.question.knowledge_name }}</span>
            <el-button :disabled="current === questions.length - 1" @click="go(current + 1)">
              下一题<el-icon><ArrowRight /></el-icon>
            </el-button>
          </div>
        </section>

        <aside class="practice__side">
          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">答题卡</div>
            <div class="sheet">
              <button
                v-for="(item, index) in questions"
                :key="item.question.id"
                type="button"
                class="sheet__cell"
                :class="{
                  'sheet__cell--active': index === current,
                  'sheet__cell--answered': (answers[item.question.id]?.length ?? 0) > 0,
                }"
                @click="go(index)"
              >
                {{ index + 1 }}
              </button>
            </div>
            <el-progress :percentage="progress" :stroke-width="7" class="sheet__progress" />
            <p class="sheet__hint">已作答 {{ answeredCount }} / {{ questions.length }}</p>
            <el-button type="primary" class="sheet__submit" :loading="submitting" @click="submit">
              提交试卷
            </el-button>
          </section>

          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">作答须知</div>
            <ul class="tips">
              <li>提交后立即判分，并按知识点更新掌握度。</li>
              <li>答错的题会自动进入错题本，可稍后订正。</li>
              <li>重复提交同一份答卷会命中幂等键，不会重复计分。</li>
              <li>中途离开会保留草稿，下次进入自动恢复。</li>
            </ul>
          </section>
        </aside>
      </div>
      <el-empty v-else-if="!loading" description="试卷中没有题目" />
    </AsyncState>
  </div>
</template>

<style scoped>
.practice__grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 16px;
  align-items: start;
}

@media (max-width: 1000px) {
  .practice__grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.question-card {
  min-height: 420px;
  display: flex;
  flex-direction: column;
}

.question-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px dashed var(--kt-border);
}

.question-card__index {
  font-size: 13px;
  font-weight: 600;
  color: var(--kt-primary);
}

.question-card__tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.question-card__stem {
  margin: 22px 0 20px;
  font-size: 16px;
  line-height: 1.9;
  font-weight: 500;
}

.option-group {
  display: flex;
  flex-direction: column;
  gap: 12px;
  align-items: stretch;
}

.option {
  margin: 0;
  padding: 12px 14px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  transition: all 0.16s ease;
  height: auto;
}

.option:hover {
  border-color: var(--kt-primary);
  background: #f7faff;
}

.option :deep(.el-radio__label),
.option :deep(.el-checkbox__label) {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 14px;
  line-height: 1.6;
}

.option__key {
  display: inline-grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #eef3ff;
  color: var(--kt-primary);
  font-size: 12px;
  font-weight: 600;
}

.fill-input {
  max-width: 320px;
}

.question-card__foot {
  margin-top: auto;
  padding-top: 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
}

.practice__side {
  display: flex;
  flex-direction: column;
  gap: 16px;
  position: sticky;
  top: 76px;
}

.sheet {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}

.sheet__cell {
  aspect-ratio: 1;
  border-radius: 8px;
  border: 1px solid var(--kt-border);
  background: #fbfcfe;
  color: var(--kt-text-secondary);
  font-size: 12.5px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.sheet__cell:hover {
  border-color: var(--kt-primary);
}

.sheet__cell--answered {
  background: #e8f0ff;
  border-color: #b9cdfb;
  color: var(--kt-primary-deep);
  font-weight: 600;
}

.sheet__cell--active {
  outline: 2px solid var(--kt-primary);
  outline-offset: 1px;
}

.sheet__progress {
  margin-top: 16px;
}

.sheet__hint {
  margin: 8px 0 14px;
  font-size: 11.5px;
  color: var(--kt-text-muted);
}

.sheet__submit {
  width: 100%;
}

.tips {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--kt-text-muted);
}
</style>
