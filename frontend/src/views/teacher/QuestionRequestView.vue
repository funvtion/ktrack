<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  courseApi,
  isMockMode,
  questionApi,
  questionRequestApi,
  type Course,
  type KnowledgeNode,
  type QuestionRequestBaseline,
  type QuestionRequestSummary,
  type QuestionType,
} from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionCsvImportDialog from '@/components/QuestionCsvImportDialog.vue'

const REQUEST_TYPE_LABEL: Record<string, string> = {
  create: '新增题目',
  update: '修改题目',
  delete: '删除题目',
  set_status: '发布/停用',
  import_batch: 'CSV 批量导入',
}

const QUESTION_TYPES: { label: string; value: QuestionType }[] = [
  { label: '单选', value: 'single_choice' },
  { label: '多选', value: 'multiple_choice' },
  { label: '判断', value: 'true_false' },
  { label: '填空', value: 'fill_blank' },
]

const route = useRoute()
const courses = ref<Pick<Course, 'id' | 'code' | 'name'>[]>([])
const courseId = ref('')
const loadingCourses = ref(true)
const status = ref('')
const loading = ref(false)
const error = ref('')
const rows = ref<QuestionRequestSummary[]>([])
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)

const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<Record<string, unknown> | null>(null)

const createVisible = ref(false)
const importVisible = ref(false)
const submitting = ref(false)
const target = ref<QuestionRequestBaseline | null>(null)
const targetLoading = ref(false)
const targetError = ref('')
let targetGeneration = 0
const form = reactive({
  request_type: 'create' as 'create' | 'update' | 'delete' | 'set_status' | 'import_batch',
  target_question_id: '',
  code: '',
  question_type: 'single_choice' as QuestionType,
  stem: '',
  difficulty: 1,
  knowledge_point_id: '',
  optionsText: '',
  answerText: '{"choice":"A"}',
  statusValue: 'published',
  rowsText: '',
})

const targetOptions = ref<{ id: string; label: string }[]>([])
const knowledgeOptions = ref<{ id: string; label: string }[]>([])
const requiresTarget = computed(() => ['update', 'delete', 'set_status'].includes(form.request_type))

const canSubmit = computed(() => {
  if (!courseId.value) return false
  if (requiresTarget.value && (targetLoading.value || !target.value || target.value.id !== form.target_question_id)) return false
  if (form.request_type === 'delete' || form.request_type === 'set_status') return true
  if (form.request_type === 'import_batch') return Boolean(form.rowsText.trim())
  return Boolean(form.code.trim() && form.stem.trim() && form.knowledge_point_id)
})

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

function statusTag(type: string): 'success' | 'warning' | 'info' | 'danger' {
  if (type === 'pending') return 'warning'
  if (type === 'approved') return 'success'
  if (type === 'rejected') return 'danger'
  return 'info'
}

function flattenTree(nodes: KnowledgeNode[], depth = 0): { id: string; label: string }[] {
  const result: { id: string; label: string }[] = []
  nodes.forEach((node) => {
    result.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
    result.push(...flattenTree(node.children, depth + 1))
  })
  return result
}

async function loadCourses(): Promise<void> {
  loadingCourses.value = true
  error.value = ''
  try {
    courses.value = isMockMode
      ? (await courseApi.list({ page: 1, page_size: 100 })).items
      : (await courseApi.teaching()).map(({ course_id, code, name }) => ({ id: course_id, code, name }))
    const requested = courses.value.find((course) => course.id === route.query.course_id)
    courseId.value = requested?.id ?? courses.value[0]?.id ?? ''
    if (requested && typeof route.query.question_id === 'string') {
      await openUpdate(route.query.question_id)
    } else if (!requested && typeof route.query.question_id === 'string') {
      ElMessage.warning('仅能申请修改自己实际授课课程的题目')
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '授课课程加载失败'
  } finally {
    loadingCourses.value = false
  }
}

async function loadCourseOptions(): Promise<void> {
  const currentCourse = courseId.value
  targetOptions.value = []
  knowledgeOptions.value = []
  if (!currentCourse) return
  try {
    const [tree, questions] = await Promise.all([
      courseApi.tree(currentCourse),
      questionApi.list({ course_id: currentCourse, page_size: 100 }),
    ])
    if (currentCourse !== courseId.value) return
    knowledgeOptions.value = flattenTree(tree.nodes)
    targetOptions.value = questions.items.map((question) => ({
      id: question.id,
      label: `${question.code} · ${question.stem.slice(0, 24)}`,
    }))
  } catch (err) {
    if (currentCourse === courseId.value) showError(err, '课程选项加载失败')
  }
}

async function load(): Promise<void> {
  if (!courseId.value) return
  loading.value = true
  error.value = ''
  try {
    const result = await questionRequestApi.list({
      course_id: courseId.value,
      status: status.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '申请列表加载失败'
  } finally {
    loading.value = false
  }
}

async function openDetail(row: QuestionRequestSummary): Promise<void> {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = (await questionRequestApi.detail(row.id)) as unknown as Record<string, unknown>
  } catch (err) {
    showError(err, '申请详情加载失败')
  } finally {
    detailLoading.value = false
  }
}

function resetForm(): void {
  targetGeneration += 1
  target.value = null
  targetLoading.value = false
  targetError.value = ''
  form.request_type = 'create'
  form.target_question_id = ''
  form.code = ''
  form.question_type = 'single_choice'
  form.stem = ''
  form.difficulty = 1
  form.knowledge_point_id = ''
  form.optionsText = ''
  form.answerText = '{"choice":"A"}'
  form.statusValue = 'published'
  form.rowsText = ''
}

function openCreate(): void {
  resetForm()
  createVisible.value = true
  void loadCourseOptions()
}

async function openUpdate(questionId: string): Promise<void> {
  resetForm()
  form.request_type = 'update'
  createVisible.value = true
  const currentCourse = courseId.value
  await loadCourseOptions()
  if (!createVisible.value || currentCourse !== courseId.value || form.request_type !== 'update') return
  form.target_question_id = questionId
  await loadTarget()
}

async function loadTarget(): Promise<void> {
  const generation = ++targetGeneration
  const id = form.target_question_id
  target.value = null
  targetError.value = ''
  targetLoading.value = Boolean(id)
  if (!id) return
  try {
    const question = await questionRequestApi.baseline(id)
    if (generation !== targetGeneration) return
    if (question.course_id !== courseId.value) throw new Error('目标题目不属于所选课程')
    if (!targetOptions.value.some((item) => item.id === id)) {
      targetOptions.value.unshift({ id, label: `${question.code} · ${question.stem.slice(0, 24)}` })
    }
    form.code = question.code
    form.question_type = question.question_type
    form.stem = question.stem
    form.difficulty = question.difficulty
    form.knowledge_point_id = question.knowledge_point_id
    form.optionsText = question.options?.choices?.join('\n') ?? ''
    form.answerText = JSON.stringify(question.correct_answer, null, 2)
    target.value = question
  } catch (err) {
    if (generation === targetGeneration) {
      const m2 = m2ErrorOf(err)
      targetError.value = m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : '目标题目加载失败'
    }
  } finally {
    if (generation === targetGeneration) targetLoading.value = false
  }
}

function parseOptions(): { choices: string[] } | null {
  const lines = form.optionsText
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
  return lines.length ? { choices: lines } : null
}

function buildPayload(): Record<string, unknown> {
  const original = form.request_type === 'update' ? target.value : null
  const options = original && (original.options?.choices?.join('\n') ?? '') === form.optionsText
    ? original.options
    : parseOptions()
  return {
    code: form.code.trim(),
    question_type: form.question_type,
    stem: form.stem.trim(),
    options,
    correct_answer: JSON.parse(form.answerText) as Record<string, unknown>,
    difficulty: form.difficulty,
    knowledge_point_id: form.knowledge_point_id,
  }
}

async function submit(): Promise<void> {
  if (!canSubmit.value) {
    ElMessage.warning('请补全必填项')
    return
  }
  submitting.value = true
  try {
    if (form.request_type === 'import_batch') {
      const parsed = JSON.parse(form.rowsText) as unknown
      if (!Array.isArray(parsed) || !parsed.length) {
        ElMessage.error('批量导入 rows 必须是非空 JSON 数组')
        return
      }
      const result = await questionRequestApi.create({
        course_id: courseId.value,
        request_type: 'import_batch',
        payload: {
          rows: parsed as never,
          row_count: parsed.length,
        },
      })
      ElMessage.success(`导入申请已提交：${result.id}`)
    } else {
      const base = {
        course_id: courseId.value,
        request_type: form.request_type,
        target_question_id: requiresTarget.value ? target.value?.id : undefined,
        base_content_hash: requiresTarget.value ? target.value?.content_hash : undefined,
      }
      let payload: Record<string, unknown> = {}
      if (form.request_type === 'create' || form.request_type === 'update') {
        payload = buildPayload()
      } else if (form.request_type === 'set_status') {
        payload = { status: form.statusValue }
      }
      const result = await questionRequestApi.create({
        ...base,
        payload,
      } as never)
      ElMessage.success(`申请已提交：${result.id}`)
    }
    createVisible.value = false
    await load()
  } catch (err) {
    showError(err, '申请提交失败')
  } finally {
    submitting.value = false
  }
}

async function withdraw(row: QuestionRequestSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(`撤回申请 ${row.id.slice(0, 8)}？`, '撤回申请', {
      type: 'warning',
      confirmButtonText: '撤回',
    })
  } catch {
    return
  }
  try {
    await questionRequestApi.withdraw(row.id)
    ElMessage.success('已撤回')
    await load()
  } catch (err) {
    showError(err, '撤回失败')
  }
}

watch(courseId, () => {
  page.value = 1
  void load()
  if (createVisible.value) {
    const requestType = form.request_type
    resetForm()
    form.request_type = requestType
    void loadCourseOptions()
  }
}, { flush: 'sync' })

onMounted(loadCourses)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="题目申请" subtitle="教师对正式题库的新增、修改、删除、发布/停用均需提交申请，由管理员审核；管理员仍可直接维护正式题库。">
      <template #actions>
        <el-button :disabled="!courseId" @click="importVisible = true">CSV 导入申请</el-button>
        <el-button type="primary" :disabled="!courseId" @click="openCreate">提交申请</el-button>
      </template>
    </PageHeader>

    <div class="toolbar">
      <el-select v-model="courseId" placeholder="选择课程" class="toolbar__course" filterable>
        <el-option v-for="course in courses" :key="course.id" :label="`${course.code} · ${course.name}`" :value="course.id" />
      </el-select>
      <el-select v-model="status" placeholder="全部状态" clearable class="toolbar__status" @change="() => { page = 1; load() }">
        <el-option label="待审核" value="pending" />
        <el-option label="已通过" value="approved" />
        <el-option label="已驳回" value="rejected" />
        <el-option label="已撤回" value="withdrawn" />
      </el-select>
      <el-button @click="load">刷新</el-button>
      <span class="kt-muted toolbar__count">共 {{ total }} 条</span>
    </div>

    <AsyncState :loading="loading || loadingCourses" :error="error" :empty="!rows.length" :empty-text="courseId ? '还没有申请' : '当前没有可提交题目申请的授课课程'" @retry="courseId ? load() : loadCourses()">
      <el-table :data="rows" stripe>
        <el-table-column label="类型" width="120">
          <template #default="{ row }">{{ REQUEST_TYPE_LABEL[row.request_type] ?? row.request_type }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="目标题" min-width="200">
          <template #default="{ row }">
            <span class="kt-mono">{{ row.target_question_id ?? '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="基准" min-width="180">
          <template #default="{ row }">
            <span v-if="row.base_version_no">v{{ row.base_version_no }}</span>
            <span v-else-if="row.base_content_hash" class="kt-mono">{{ row.base_content_hash.slice(0, 12) }}…</span>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="提交时间" width="180">
          <template #default="{ row }">{{ row.created_at }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" @click="openDetail(row)">详情</el-button>
            <el-button v-if="row.status === 'pending'" text type="danger" @click="withdraw(row)">撤回</el-button>
          </template>
        </el-table-column>
      </el-table>
    </AsyncState>

    <div v-if="total > pageSize" class="pager">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="load" />
    </div>

    <el-drawer v-model="detailVisible" title="申请详情" size="560px">
      <div v-loading="detailLoading">
        <pre v-if="detail" class="json">{{ JSON.stringify(detail, null, 2) }}</pre>
      </div>
    </el-drawer>

    <QuestionCsvImportDialog v-model="importVisible" :course-id="courseId" request-only @completed="load" />

    <el-dialog v-model="createVisible" :title="form.request_type === 'update' ? '申请修改题目' : '提交题目申请'" width="720px" destroy-on-close>
      <el-form label-width="110px">
        <el-form-item label="课程">
          <el-select v-model="courseId" class="full" filterable>
            <el-option v-for="course in courses" :key="course.id" :label="`${course.code} · ${course.name}`" :value="course.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="申请类型">
          <el-select v-model="form.request_type" class="full">
            <el-option v-for="(label, value) in REQUEST_TYPE_LABEL" :key="value" :label="value === 'import_batch' ? '批量导入 JSON' : label" :value="value" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="requiresTarget" label="目标题目">
          <el-select v-model="form.target_question_id" :loading="targetLoading" class="full" filterable @change="loadTarget">
            <el-option v-for="item in targetOptions" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="requiresTarget && targetError">
          <span>{{ targetError }}</span>
          <el-button text type="primary" @click="loadTarget">重试</el-button>
        </el-form-item>
        <el-form-item v-if="form.request_type === 'set_status'" label="目标状态">
          <el-select v-model="form.statusValue" class="full">
            <el-option label="发布" value="published" />
            <el-option label="停用" value="retired" />
            <el-option label="草稿" value="draft" />
          </el-select>
        </el-form-item>
        <template v-if="form.request_type === 'create' || (form.request_type === 'update' && target)">
          <el-form-item label="题目编码">
            <el-input v-model="form.code" :readonly="form.request_type === 'update'" placeholder="ALG-101" />
          </el-form-item>
          <el-form-item label="题型">
            <el-select v-model="form.question_type" class="full">
              <el-option v-for="item in QUESTION_TYPES" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item label="知识点">
            <el-select v-model="form.knowledge_point_id" class="full" filterable>
              <el-option v-for="item in knowledgeOptions" :key="item.id" :label="item.label" :value="item.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="题干">
            <el-input v-model="form.stem" type="textarea" :rows="3" />
          </el-form-item>
          <el-form-item label="选项（每行一个）">
            <el-input v-model="form.optionsText" type="textarea" :rows="4" placeholder="A. 选项一&#10;B. 选项二" />
          </el-form-item>
          <el-form-item label="正确答案 JSON">
            <el-input v-model="form.answerText" type="textarea" :rows="2" placeholder='{"choice":"A"}' />
          </el-form-item>
          <el-form-item label="难度">
            <el-input-number v-model="form.difficulty" :min="1" :max="5" />
          </el-form-item>
        </template>
        <el-form-item v-if="form.request_type === 'import_batch'" label="导入行 JSON">
          <el-input v-model="form.rowsText" type="textarea" :rows="8" placeholder='[{"code":"Q-1","question_type":"single_choice",...}]' />
          <p class="hint kt-muted">此处粘贴题目行 JSON。上传文件请使用页面顶部的「CSV 导入申请」。</p>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" :disabled="!canSubmit" @click="submit">提交申请</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 14px;
}
.toolbar__course {
  width: 260px;
}
.toolbar__status {
  width: 140px;
}
.toolbar__count {
  margin-left: auto;
  font-size: 12.5px;
}
.full {
  width: 100%;
}
.json {
  margin: 0;
  padding: 12px;
  background: #f7f9fd;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.hint {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
}
.pager {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
</style>
