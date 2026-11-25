<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import {
  courseApi,
  questionApi,
  type Course,
  type KnowledgeNode,
  type QuestionOption,
  type QuestionStatus,
  type QuestionType,
} from '@/api'
import { questionTypeLabel, questionTypeOptions } from '@/utils/format'
import { useSessionStore } from '@/stores/session'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const isAdmin = computed(() => session.hasRole('admin'))
const editingId = computed(() => (route.params.id ? String(route.params.id) : null))

const loading = ref(true)
const error = ref('')
const saving = ref(false)
const courses = ref<Course[]>([])
const tree = ref<KnowledgeNode[]>([])
const formRef = ref<FormInstance>()

const form = reactive({
  course_id: '',
  knowledge_point_id: '',
  code: '',
  question_type: 'single_choice' as QuestionType,
  stem: '',
  difficulty: 3,
  status: 'draft' as QuestionStatus,
  options: [
    { key: 'A', text: '' },
    { key: 'B', text: '' },
  ] as QuestionOption[],
  answerKey: 'A',
  answerKeys: ['A'] as string[],
  answerBool: true,
  answerText: '',
})

const isChoice = computed(() => ['single_choice', 'multiple_choice'].includes(form.question_type))

const knowledgeOptions = computed(() => {
  const rows: { id: string; label: string }[] = []
  const walk = (nodes: KnowledgeNode[], depth: number): void => {
    nodes.forEach((node) => {
      rows.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
      walk(node.children, depth + 1)
    })
  }
  walk(tree.value, 0)
  return rows
})

const rules: FormRules = {
  course_id: [{ required: true, message: '请选择课程', trigger: 'change' }],
  knowledge_point_id: [{ required: true, message: '请选择知识点', trigger: 'change' }],
  code: [{ required: true, message: '请输入题目编码', trigger: 'blur' }],
  stem: [{ required: true, message: '请输入题干', trigger: 'blur' }],
}

function addOption(): void {
  if (form.options.length >= 6) {
    ElMessage.warning('最多 6 个选项')
    return
  }
  const key = String.fromCharCode(65 + form.options.length)
  form.options.push({ key, text: '' })
}

function removeOption(index: number): void {
  if (form.options.length <= 2) {
    ElMessage.warning('选择题至少保留 2 个选项')
    return
  }
  const removed = form.options[index]
  // C-04：删除后重新编号时必须按「旧 key → 新 key」映射答案，
  // 否则正确答案会从原 C 漂移到原 D。
  const remaining = form.options.filter((_, order) => order !== index)
  const mapping = new Map<string, string>()
  remaining.forEach((option, order) => {
    mapping.set(option.key, String.fromCharCode(65 + order))
  })

  const remappedSingle = form.answerKey === removed.key ? '' : mapping.get(form.answerKey) ?? form.answerKey
  const remappedMultiple = form.answerKeys
    .filter((key) => key !== removed.key)
    .map((key) => mapping.get(key) ?? key)

  remaining.forEach((option, order) => {
    option.key = String.fromCharCode(65 + order)
  })
  form.options = remaining
  form.answerKey = remappedSingle || remaining[0]?.key || 'A'
  form.answerKeys = remappedMultiple.length ? remappedMultiple : [remaining[0]?.key ?? 'A']
}

function resetForType(type: QuestionType): void {
  if (type === 'multiple_choice') {
    form.answerKeys = form.options.length ? [form.options[0].key] : []
  } else if (type === 'single_choice') {
    form.answerKey = form.options[0]?.key ?? 'A'
  }
}

// 正确答案 → 后端 choice/choices/answer/text 的转换由 api/questions.ts 统一负责（C-02）

function validateBusiness(): string | null {
  if (isChoice.value) {
    const filled = form.options.filter((option) => option.text.trim())
    if (filled.length < 2) return '选择题至少需要 2 个有内容的选项'
    if (form.question_type === 'single_choice' && !filled.some((option) => option.key === form.answerKey)) {
      return '正确选项必须存在于已填写的选项中'
    }
    if (form.question_type === 'multiple_choice') {
      if (!form.answerKeys.length) return '多选题至少选择一个正确选项'
      if (form.answerKeys.some((key) => !filled.some((option) => option.key === key))) {
        return '正确选项必须存在于已填写的选项中'
      }
    }
  }
  if (form.question_type === 'fill_blank' && !form.answerText.trim()) return '填空题必须填写参考答案'
  return null
}

async function loadCourses(): Promise<void> {
  const result = await courseApi.list({ page: 1, page_size: 50 })
  courses.value = result.items
}

async function loadTree(): Promise<void> {
  if (!form.course_id) {
    tree.value = []
    return
  }
  tree.value = (await courseApi.tree(form.course_id)).nodes
}

async function loadQuestion(): Promise<void> {
  if (!editingId.value) return
  // 后端没有 GET /questions/{id}：用列表的 code 精确回查（C-02）
  const courseId = String(route.query.course_id ?? '')
  const code = String(route.query.code ?? '')
  const question = await questionApi.find(courseId, code)
  if (!question) throw new Error('题目不存在或已被停用')
  form.course_id = question.course_id
  form.knowledge_point_id = question.knowledge_point_id
  form.code = question.code
  form.question_type = question.question_type
  form.stem = question.stem
  form.difficulty = question.difficulty
  form.status = question.status
  form.options = question.options?.length
    ? question.options.map((option) => ({ ...option }))
    : [
        { key: 'A', text: '' },
        { key: 'B', text: '' },
      ]
  const answer = question.correct_answer
  if (Array.isArray(answer.keys)) form.answerKeys = (answer.keys as string[]).map(String)
  if (typeof answer.key === 'string') form.answerKey = answer.key
  if (typeof answer.value === 'boolean') form.answerBool = answer.value
  if (typeof answer.text === 'string') form.answerText = answer.text
}

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  const businessError = validateBusiness()
  if (businessError) {
    ElMessage.error(businessError)
    return
  }
  saving.value = true
  try {
    const draft = {
      course_id: form.course_id,
      knowledge_point_id: form.knowledge_point_id,
      code: form.code,
      question_type: form.question_type,
      stem: form.stem,
      difficulty: form.difficulty,
      options: form.options.filter((option) => option.text.trim()),
      answerKey: form.answerKey,
      answerKeys: form.answerKeys,
      answerBool: form.answerBool,
      answerText: form.answerText,
    }
    if (editingId.value) {
      await questionApi.update(editingId.value, draft)
      ElMessage.success('题目已保存为草稿内容（正式发布由管理员审批，当前为原型）')
    } else {
      await questionApi.create(draft)
      ElMessage.success('已创建草稿题目（正式发布由管理员审批，当前为原型）')
    }
    await router.push('/teach/questions')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

watch(
  () => form.course_id,
  async () => {
    form.knowledge_point_id = ''
    await loadTree()
  },
)

watch(
  () => form.question_type,
  (type) => resetForType(type),
)

async function init(): Promise<void> {
  if (!isAdmin.value) {
    await router.replace('/teach/question-requests')
    return
  }
  loading.value = true
  error.value = ''
  try {
    await loadCourses()
    await loadQuestion()
    if (!form.course_id) {
      form.course_id = String(route.query.course_id ?? '') || courses.value[0]?.id || ''
    }
    await loadTree()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '题目加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(init)
</script>

<template>
  <div class="kt-page">
    <PageHeader :title="editingId ? '编辑题目' : '新建题目'" subtitle="管理员直接维护正式题库：保存会写正式题与版本/审计；教师请使用题目申请，由管理员审核。" back>
      <template #actions>
        <el-button @click="router.push('/teach/questions')">返回题库</el-button>
        <el-button :loading="saving" @click="submit">保存草稿</el-button>
        <el-tooltip content="BR-04/12：审批与版本 API 未交付，发布流程暂不可用">
          <span>
            <el-button type="primary" disabled>提交发布申请</el-button>
          </span>
        </el-tooltip>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="init">
      <div class="editor-layout">
        <section class="kt-card kt-card--pad">
          <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
            <div class="form-row">
              <el-form-item label="课程" prop="course_id">
                <el-select v-model="form.course_id" placeholder="选择课程" class="full">
                  <el-option v-for="course in courses" :key="course.id" :label="course.name" :value="course.id" />
                </el-select>
              </el-form-item>
              <el-form-item label="知识点" prop="knowledge_point_id">
                <el-select v-model="form.knowledge_point_id" placeholder="选择知识点" class="full" filterable>
                  <el-option v-for="item in knowledgeOptions" :key="item.id" :label="item.label" :value="item.id" />
                </el-select>
              </el-form-item>
            </div>

            <div class="form-row">
              <el-form-item label="题目编码" prop="code">
                <el-input v-model="form.code" placeholder="Q-LINEAR-1" />
              </el-form-item>
              <el-form-item label="题型">
                <el-select v-model="form.question_type" class="full">
                  <el-option v-for="item in questionTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
              <el-form-item label="难度">
                <el-rate v-model="form.difficulty" :max="5" show-score score-template="{value} 星" />
              </el-form-item>
            </div>

            <el-form-item label="题干" prop="stem">
              <el-input v-model="form.stem" type="textarea" :rows="3" placeholder="输入题干，支持纯文本" />
            </el-form-item>

            <template v-if="isChoice">
              <div class="section-label">
                选项
                <el-button text size="small" type="primary" @click="addOption">添加选项</el-button>
              </div>
              <div class="options-editor">
                <div v-for="(option, index) in form.options" :key="option.key" class="option-row">
                  <span class="option-key">{{ option.key }}</span>
                  <el-input v-model="option.text" :placeholder="`选项 ${option.key} 内容`" />
                  <el-button text type="danger" @click="removeOption(index)">删除</el-button>
                </div>
              </div>
            </template>

            <el-form-item :label="`正确答案（${questionTypeLabel[form.question_type]}）`" class="answer-item">
              <el-radio-group v-if="form.question_type === 'single_choice'" v-model="form.answerKey">
                <el-radio v-for="option in form.options" :key="option.key" :value="option.key">{{ option.key }}</el-radio>
              </el-radio-group>

              <el-checkbox-group v-else-if="form.question_type === 'multiple_choice'" v-model="form.answerKeys">
                <el-checkbox v-for="option in form.options" :key="option.key" :value="option.key">{{ option.key }}</el-checkbox>
              </el-checkbox-group>

              <el-radio-group v-else-if="form.question_type === 'true_false'" v-model="form.answerBool">
                <el-radio :value="true">正确</el-radio>
                <el-radio :value="false">错误</el-radio>
              </el-radio-group>

              <el-input v-else v-model="form.answerText" placeholder="参考答案，判分时忽略大小写与空格" class="answer-input" />
            </el-form-item>

            <el-form-item label="状态">
              <el-tag :type="form.status === 'published' ? 'success' : form.status === 'retired' ? 'warning' : 'info'">
                {{ form.status === 'published' ? '已发布' : form.status === 'retired' ? '已停用' : '草稿' }}
              </el-tag>
              <span class="kt-muted status-hint">状态流转需管理员审批（BR-04），编辑页不直接切换</span>
            </el-form-item>
          </el-form>
        </section>

        <aside class="editor-side">
          <div class="kt-card kt-card--pad preview">
            <div class="kt-section-title">学生视角预览</div>
            <div class="preview__meta">
              <QuestionTypeTag :type="form.question_type" />
              <el-tag size="small" type="info" effect="plain">难度 {{ form.difficulty }}/5</el-tag>
            </div>
            <p class="preview__stem">{{ form.stem || '题干会显示在这里' }}</p>
            <el-radio-group v-if="isChoice" class="preview__options">
              <el-radio v-for="option in form.options.filter((item) => item.text.trim())" :key="option.key" :value="option.key">
                {{ option.key }}. {{ option.text }}
              </el-radio>
            </el-radio-group>
            <el-radio-group v-else-if="form.question_type === 'true_false'" class="preview__options">
              <el-radio value="true">正确</el-radio>
              <el-radio value="false">错误</el-radio>
            </el-radio-group>
            <el-input v-else placeholder="学生填写答案" disabled />

            <div class="preview__answer">
              <span class="kt-muted">参考答案</span>
              <strong class="kt-mono">
                {{ form.question_type === 'multiple_choice' ? form.answerKeys.join('、') || '—'
                  : form.question_type === 'true_false' ? (form.answerBool ? '正确' : '错误')
                  : form.question_type === 'fill_blank' ? form.answerText || '—'
                  : form.answerKey }}
              </strong>
            </div>
          </div>

          <div class="kt-card kt-card--pad">
            <div class="kt-section-title">校验规则</div>
            <ul class="rules">
              <li>单选题：正确项必须属于已填写选项。</li>
              <li>多选题：至少一个正确项，且全部属于已填写选项。</li>
              <li>判断题：布尔答案，不允许空。</li>
              <li>填空题：参考答案不能为空，判分忽略大小写与空格。</li>
              <li>难度 1–5，会被组卷和推荐直接使用。</li>
            </ul>
          </div>
        </aside>
      </div>
    </AsyncState>
  </div>
</template>

<style scoped>
.editor-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(300px, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1050px) {
  .editor-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}

.form-row:first-child,
.form-row:nth-child(2) {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.section-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 600;
  color: var(--kt-text-secondary);
  margin: 4px 0 10px;
}

.options-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 18px;
}

.option-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.option-key {
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 7px;
  background: #eef3ff;
  color: var(--kt-primary);
  font-size: 12px;
  font-weight: 600;
}

.answer-item :deep(.el-form-item__content) {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}

.answer-input {
  max-width: 320px;
}

.editor-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
  position: sticky;
  top: 76px;
}

.preview__meta {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}

.preview__stem {
  margin: 0 0 14px;
  font-size: 14px;
  line-height: 1.8;
  min-height: 44px;
}

.preview__options {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: stretch;
}

.preview__answer {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px dashed var(--kt-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
}

.rules {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--kt-text-muted);
}

.full {
  width: 100%;
}

@media (max-width: 760px) {
  .form-row,
  .form-row:first-child,
  .form-row:nth-child(2) {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
