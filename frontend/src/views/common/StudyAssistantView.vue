<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { classApi, learningApi, type ClassGroup } from '@/api'
import { studyAssistantApi, type AssistantState, type StudentIntent, type StudyExample } from '@/api/studyAssistant'
import PageHeader from '@/components/PageHeader.vue'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'

const route = useRoute()
const teacher = computed(() => route.name === 'teacher-assistant')
const intents: { value: StudentIntent; label: string }[] = [
  { value: 'mastery', label: '我的薄弱知识点' },
  { value: 'review', label: '生成复习计划' },
  { value: 'wrong', label: '讲解已交卷错题' },
  { value: 'example', label: '讲解学习例题' },
]
const prompts = ['这个班有哪些共性错题？', '下一节课应该优先讲评哪些知识点？', '总结近期掌握情况，并给出下一步建议。']
const intent = ref<StudentIntent>('mastery')
const selectedItem = ref('')
const wrongChoices = ref<{ id: string; label: string }[]>([])
const exampleItems = ref<StudyExample[]>([])
const exampleCourseId = ref('')
const loadingChoices = ref(false)
const wrongPage = ref(1)
const wrongTotal = ref(0)
const state = ref<AssistantState>()
const classroom = ref<ClassGroup[]>([])
const members = ref<{ id: string; name: string }[]>([])
const classId = ref('')
const studentId = ref('')
const question = ref('')
const error = ref('')
const initError = ref('')
const answer = ref('')
const waiting = ref(false)
const needsItem = computed(() => intent.value === 'example' || intent.value === 'wrong')
const exampleCourses = computed(() => Array.from(
  new Map(exampleItems.value.map((item) => [item.course_id, item.course_name])),
  ([id, name]) => ({ id, name }),
))
const choices = computed(() => intent.value === 'example'
  ? exampleItems.value
      .filter((item) => item.course_id === exampleCourseId.value)
      .map((item) => ({ id: item.id, label: `${item.knowledge_point_name} · ${item.stem}` }))
  : wrongChoices.value)
const enabled = computed(() => teacher.value
  ? Boolean(classId.value && question.value.trim())
  : Boolean(state.value?.configured && !state.value?.blocked && (!needsItem.value || (!loadingChoices.value && selectedItem.value))))
let poll: ReturnType<typeof setInterval> | undefined
let request: AbortController | undefined
let initGeneration = 0
let choiceGeneration = 0

function message(err: unknown) {
  const detail = m2ErrorOf(err)
  return detail ? m2ErrorMessage(detail) : err instanceof Error ? err.message : '学习助手暂时不可用'
}

function clearAnswer() {
  request?.abort()
  request = undefined
  waiting.value = false
  answer.value = ''
  error.value = ''
}

async function refreshState() {
  const generation = initGeneration
  try {
    const current = await studyAssistantApi.state()
    if (teacher.value || generation !== initGeneration) return
    const previouslyBlocked = state.value?.blocked
    state.value = current
    if (current.blocked && !previouslyBlocked) clearAnswer()
    if (!current.blocked && previouslyBlocked && needsItem.value) void loadChoices()
    initError.value = ''
  } catch (err) {
    if (!teacher.value && generation === initGeneration) {
      state.value = undefined
      initError.value = message(err)
    }
  }
}

async function loadChoices() {
  if (teacher.value || !needsItem.value || state.value?.blocked) return
  const generation = ++choiceGeneration
  loadingChoices.value = true
  try {
    const wrong = intent.value === 'wrong'
    if (wrong) {
      const data = await learningApi.wrongQuestions({ page: wrongPage.value, size: 20 })
      if (generation !== choiceGeneration) return
      wrongTotal.value = data.total
      wrongChoices.value = data.items.map((item) => ({ id: item.id, label: item.question.stem }))
    } else {
      const data = await studyAssistantApi.examples()
      if (generation !== choiceGeneration) return
      exampleItems.value = data
      if (!exampleCourses.value.some((course) => course.id === exampleCourseId.value)) {
        exampleCourseId.value = exampleCourses.value[0]?.id ?? ''
      }
      if (!choices.value.some((item) => item.id === selectedItem.value)) selectedItem.value = ''
    }
  } catch (err) {
    if (generation === choiceGeneration) error.value = message(err)
  } finally {
    if (generation === choiceGeneration) loadingChoices.value = false
  }
}

async function loadMembers() {
  clearAnswer()
  const id = classId.value
  const generation = initGeneration
  studentId.value = ''
  members.value = []
  if (!id) return
  try {
    const rows = await studyAssistantApi.students(id)
    if (generation === initGeneration && classId.value === id) members.value = rows
  } catch (err) {
    if (generation === initGeneration && classId.value === id) error.value = message(err)
  }
}

async function initialize() {
  const generation = ++initGeneration
  clearAnswer()
  initError.value = ''
  if (!teacher.value) {
    await refreshState()
    return
  }
  try {
    const rows = await classApi.list()
    if (generation !== initGeneration) return
    classroom.value = rows
    classId.value = rows[0]?.id ?? ''
    await loadMembers()
  } catch (err) {
    if (generation === initGeneration) initError.value = message(err)
  }
}

async function submit() {
  if (!enabled.value || waiting.value) return
  clearAnswer()
  const controller = new AbortController()
  request = controller
  waiting.value = true
  try {
    const result = teacher.value
      ? await studyAssistantApi.teacher(classId.value, studentId.value || undefined, question.value, controller.signal)
      : await studyAssistantApi.student(intent.value, selectedItem.value || undefined, controller.signal)
    if (controller === request) answer.value = result.answer
  } catch (err) {
    if (controller !== request) return
    if (m2ErrorOf(err)?.code === 'official_practice_active' && !teacher.value) void refreshState()
    error.value = message(err)
  } finally {
    if (controller === request) {
      request = undefined
      waiting.value = false
    }
  }
}

watch(teacher, () => { state.value = undefined; void initialize() })
watch(intent, () => {
  choiceGeneration += 1
  loadingChoices.value = false
  selectedItem.value = ''
  exampleItems.value = []
  wrongChoices.value = []
  wrongPage.value = 1
  clearAnswer()
  void loadChoices()
})
onMounted(() => {
  void initialize()
  poll = setInterval(() => { if (!teacher.value) void refreshState() }, 4000)
  window.addEventListener('focus', refreshOnFocus)
})
function refreshOnFocus() {
  if (!teacher.value) void refreshState()
}
onBeforeUnmount(() => {
  initGeneration += 1
  choiceGeneration += 1
  request?.abort()
  request = undefined
  if (poll) clearInterval(poll)
  window.removeEventListener('focus', refreshOnFocus)
})
</script>

<template>
  <div class="kt-page">
    <PageHeader :title="teacher ? '教学助手' : '学习助手'" />
    <el-alert v-if="initError" :title="initError" type="error" :closable="false" show-icon />
    <el-alert
      v-else-if="!teacher && state?.blocked"
      title="正式作答期间暂停使用 AI"
      description="退出页面仍会保留作答状态。交卷或老师结束作答后可继续使用。"
      type="warning"
      :closable="false"
      show-icon
    />
    <el-alert v-else-if="!teacher && state && !state.configured" title="学习助手尚未配置" type="info" :closable="false" />

    <section v-if="teacher || (state?.configured && !state.blocked)" class="kt-card assistant-panel">
      <el-form label-position="top">
        <template v-if="teacher">
          <div class="scope">
            <el-form-item label="课程班">
              <el-select v-model="classId" placeholder="选择任教课程班" @change="loadMembers">
                <el-option v-for="group in classroom" :key="group.id" :value="group.id" :label="group.name" />
              </el-select>
            </el-form-item>
            <el-form-item label="学情范围">
              <el-select v-model="studentId" filterable placeholder="整个课程班" :disabled="!classId" @change="clearAnswer">
                <el-option value="" label="整个课程班" />
                <el-option v-for="student in members" :key="student.id" :value="student.id" :label="student.name" />
              </el-select>
            </el-form-item>
          </div>
          <el-form-item label="问题">
            <el-input v-model="question" type="textarea" :rows="3" maxlength="500" show-word-limit placeholder="询问当前班级或所选学生的学习情况" />
          </el-form-item>
          <div class="suggestions">
            <el-button v-for="prompt in prompts" :key="prompt" size="small" @click="question = prompt">{{ prompt }}</el-button>
          </div>
        </template>
        <template v-else>
          <el-form-item label="学习任务">
            <el-radio-group v-model="intent">
              <el-radio-button v-for="option in intents" :key="option.value" :value="option.value">{{ option.label }}</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="intent === 'example'" label="学科">
            <el-select
              v-model="exampleCourseId"
              :loading="loadingChoices"
              :disabled="!exampleCourses.length"
              :placeholder="loadingChoices ? '正在加载学科' : '暂无可讲解的例题'"
              @change="selectedItem = ''; clearAnswer()"
            >
              <el-option v-for="course in exampleCourses" :key="course.id" :label="course.name" :value="course.id" />
            </el-select>
          </el-form-item>
          <el-form-item v-if="needsItem" label="选择题目">
            <el-select
              :key="intent === 'example' ? exampleCourseId : intent"
              v-model="selectedItem"
              :filterable="intent === 'example'"
              :loading="loadingChoices"
              :disabled="intent === 'example' && !exampleCourseId"
              :placeholder="intent === 'example' ? '选择题目，支持搜索知识点或题干' : '选择题目'"
              @change="clearAnswer"
            >
              <el-option v-for="item in choices" :key="item.id" :label="item.label" :value="item.id" />
            </el-select>
            <el-pagination
              v-if="intent === 'wrong' && wrongTotal > 20"
              v-model:current-page="wrongPage"
              :total="wrongTotal"
              :page-size="20"
              layout="prev, pager, next"
              @current-change="selectedItem = ''; clearAnswer(); loadChoices()"
            />
          </el-form-item>
        </template>
        <el-button type="primary" :disabled="!enabled" :loading="waiting" @click="submit">生成回答</el-button>
      </el-form>
      <el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="answer" />
      <div v-if="answer" class="answer" aria-live="polite">
        <h2>回答</h2>
        <p>{{ answer }}</p>
      </div>
    </section>
  </div>
</template>

<style scoped>
.assistant-panel { max-width: 860px; padding: 22px; }
.scope { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; }
.el-select { width: 100%; }
.el-radio-group, .suggestions { display: flex; flex-wrap: wrap; gap: 6px; }
.suggestions { margin-bottom: 18px; }
.suggestions .el-button { margin: 0; }
.answer { margin-top: 20px; }
.answer h2 { font-size: 16px; color: var(--kt-primary); }
.answer p { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.7; margin-bottom: 0; }
</style>
