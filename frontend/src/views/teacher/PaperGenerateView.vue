<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  courseApi,
  questionApi,
  type Course,
  type DifficultyQuota,
  type GenerateResult,
  type KnowledgeNode,
  type PaperQuestion,
  type TestPaper,
} from '@/api'
import { formatDate, questionTypeLabel } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const loading = ref(true)
const error = ref('')
const courses = ref<Course[]>([])
const tree = ref<KnowledgeNode[]>([])
const papers = ref<TestPaper[]>([])

const form = reactive({
  course_id: '',
  knowledge_ids: [] as string[],
  quotas: [
    { difficulty: 1, count: 1 },
    { difficulty: 2, count: 2 },
    { difficulty: 3, count: 1 },
    { difficulty: 4, count: 0 },
    { difficulty: 5, count: 0 },
  ] as DifficultyQuota[],
})

const generating = ref(false)
const generateError = ref('')
const generated = ref<GenerateResult | null>(null)
const totalCount = computed(() => form.quotas.reduce((sum, quota) => sum + Number(quota.count || 0), 0))
const generatedCount = computed(() => generated.value?.questions.length ?? 0)

const saveVisible = ref(false)
const saving = ref(false)
const saveForm = reactive({ title: '', score: 10 })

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

const difficultyLabel: Record<number, string> = {
  1: '1 星 · 基础',
  2: '2 星 · 较易',
  3: '3 星 · 中等',
  4: '4 星 · 较难',
  5: '5 星 · 挑战',
}

async function loadCourses(): Promise<void> {
  const result = await courseApi.list({ page: 1, size: 50 })
  courses.value = result.items
  if (!form.course_id && result.items.length) form.course_id = result.items[0].id
}

async function loadTree(): Promise<void> {
  if (!form.course_id) {
    tree.value = []
    return
  }
  tree.value = await courseApi.tree(form.course_id)
}

async function loadPapers(): Promise<void> {
  papers.value = await questionApi.papers(form.course_id)
}

async function generate(): Promise<void> {
  if (!form.knowledge_ids.length) {
    ElMessage.warning('至少选择一个知识点')
    return
  }
  if (!totalCount.value) {
    ElMessage.warning('题量不能为 0')
    return
  }
  generating.value = true
  generateError.value = ''
  generated.value = null
  try {
    generated.value = await questionApi.generate({
      course_id: form.course_id,
      knowledge_ids: form.knowledge_ids,
      quotas: form.quotas.filter((quota) => quota.count > 0),
    })
    ElMessage.success(`已生成 ${generated.value.questions.length} 道题`)
  } catch (err) {
    generateError.value = err instanceof Error ? err.message : '组卷失败'
  } finally {
    generating.value = false
  }
}

function applyPreset(kind: 'basic' | 'mixed' | 'hard'): void {
  const preset: Record<typeof kind, number[]> = {
    basic: [3, 4, 1, 0, 0],
    mixed: [1, 2, 2, 1, 0],
    hard: [0, 1, 2, 2, 1],
  }
  form.quotas.forEach((quota, index) => {
    quota.count = preset[kind][index] ?? 0
  })
}

function removeQuestion(item: PaperQuestion): void {
  if (!generated.value) return
  generated.value.questions = generated.value.questions.filter(
    (row) => row.question.id !== item.question.id,
  )
  generated.value.total_score = generated.value.questions.reduce((sum, row) => sum + row.score, 0)
}

function openSave(): void {
  if (!generated.value?.questions.length) {
    ElMessage.warning('先生成题目')
    return
  }
  saveForm.title = `${new Date().toLocaleDateString('zh-CN')} 自动组卷`
  saveForm.score = generated.value.questions[0]?.score ?? 10
  saveVisible.value = true
}

async function savePaper(): Promise<void> {
  if (!generated.value) return
  if (!saveForm.title.trim()) {
    ElMessage.warning('请填写试卷标题')
    return
  }
  saving.value = true
  try {
    const paper = await questionApi.savePaper({
      course_id: form.course_id,
      title: saveForm.title.trim(),
      question_ids: generated.value.questions.map((item) => item.question.id),
      score: saveForm.score,
    })
    ElMessage.success(`试卷「${paper.title}」已保存为草稿`)
    saveVisible.value = false
    await loadPapers()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function publish(paper: TestPaper): Promise<void> {
  try {
    await questionApi.publish(paper.id)
    paper.status = 'published'
    ElMessage.success('试卷已发布，学生端可见')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '发布失败')
  }
}

watch(
  () => form.course_id,
  async () => {
    form.knowledge_ids = []
    generated.value = null
    generateError.value = ''
    await Promise.all([loadTree(), loadPapers()])
  },
)

async function init(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    await loadCourses()
    await Promise.all([loadTree(), loadPapers()])
  } catch (err) {
    error.value = err instanceof Error ? err.message : '初始化失败'
  } finally {
    loading.value = false
  }
}

onMounted(init)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="组卷与试卷" subtitle="按知识点集合 + 难度分布自动抽题，同条件同种子结果稳定；无解时明确告知缺口，不放宽条件硬凑。">
      <template #actions>
        <el-select v-model="form.course_id" class="course-select">
          <el-option v-for="course in courses" :key="course.id" :label="course.name" :value="course.id" />
        </el-select>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="init">
      <div class="paper-layout">
        <section class="kt-card kt-card--pad">
          <div class="kt-section-title">组卷条件</div>

          <el-form label-position="top">
            <el-form-item label="知识点范围">
              <el-select
                v-model="form.knowledge_ids"
                multiple
                filterable
                collapse-tags
                collapse-tags-tooltip
                placeholder="选择一个或多个知识点"
                class="full"
              >
                <el-option v-for="item in knowledgeOptions" :key="item.id" :label="item.label" :value="item.id" />
              </el-select>
            </el-form-item>

            <div class="section-label">
              难度分布
              <span class="kt-muted">合计 {{ totalCount }} 题</span>
            </div>

            <div class="quota-list">
              <div v-for="quota in form.quotas" :key="quota.difficulty" class="quota-row">
                <span class="quota-label">{{ difficultyLabel[quota.difficulty] }}</span>
                <el-input-number v-model="quota.count" :min="0" :max="20" size="small" />
              </div>
            </div>

            <div class="presets">
              <el-button size="small" @click="applyPreset('basic')">基础卷</el-button>
              <el-button size="small" @click="applyPreset('mixed')">综合卷</el-button>
              <el-button size="small" @click="applyPreset('hard')">拔高卷</el-button>
            </div>

            <el-button type="primary" class="generate-btn" :loading="generating" @click="generate">
              <el-icon><MagicStick /></el-icon>生成题目
            </el-button>
          </el-form>

          <el-alert
            v-if="generateError"
            type="error"
            :closable="false"
            show-icon
            class="generate-error"
            title="组卷无解"
            :description="`${generateError} 建议：放宽难度分布、增加知识点范围，或先补齐题库。`"
          />
        </section>

        <section class="kt-card kt-card--pad">
          <div class="result-head">
            <div class="kt-section-title">生成结果</div>
            <div v-if="generated" class="result-meta">
              <el-tag size="small" type="success">{{ generatedCount }} 题</el-tag>
              <el-tag size="small" type="warning">总分 {{ generated.total_score }}</el-tag>
              <el-button size="small" type="primary" @click="openSave">保存为试卷</el-button>
            </div>
          </div>

          <el-empty v-if="!generated" description="设置条件后点击「生成题目」" :image-size="90" />
          <div v-else class="generated-list">
            <div v-for="(item, index) in generated.questions" :key="item.question.id" class="generated-item">
              <span class="generated-item__index">{{ index + 1 }}</span>
              <div class="generated-item__body">
                <div class="generated-item__meta">
                  <QuestionTypeTag :type="item.question.question_type" />
                  <el-tag size="small" effect="plain" type="info">{{ item.question.knowledge_name }}</el-tag>
                  <el-tag size="small" effect="plain">难度 {{ item.question.difficulty }}</el-tag>
                  <span class="kt-muted">{{ questionTypeLabel[item.question.question_type] }} · {{ item.score }} 分</span>
                </div>
                <p class="generated-item__stem">{{ item.question.stem }}</p>
              </div>
              <el-button text size="small" type="danger" @click="removeQuestion(item)">移除</el-button>
            </div>
          </div>
        </section>
      </div>

      <section class="kt-card kt-card--pad papers-section">
        <div class="kt-section-title">本课程试卷</div>
        <el-empty v-if="!papers.length" description="还没有试卷" :image-size="80" />
        <el-table v-else :data="papers" size="default">
          <el-table-column prop="title" label="试卷" min-width="220" show-overflow-tooltip />
          <el-table-column label="题量" width="90">
            <template #default="{ row }">{{ row.question_count }}</template>
          </el-table-column>
          <el-table-column label="总分" width="90">
            <template #default="{ row }">{{ row.total_score }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'published' ? 'success' : 'info'">
                {{ row.status === 'published' ? '已发布' : '草稿' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="120">
            <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status !== 'published'" text size="small" type="primary" @click="publish(row)">
                发布
              </el-button>
              <span v-else class="kt-muted">学生可见</span>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </AsyncState>

    <el-dialog v-model="saveVisible" title="保存试卷" width="420px">
      <el-form label-position="top">
        <el-form-item label="试卷标题">
          <el-input v-model="saveForm.title" placeholder="例如：一元一次方程 · 单元测" />
        </el-form-item>
        <el-form-item label="每题分值">
          <el-input-number v-model="saveForm.score" :min="1" :max="100" />
          <span class="kt-muted score-hint">总分 = {{ generatedCount }} × {{ saveForm.score }} = {{ generatedCount * saveForm.score }}</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="saveVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="savePaper">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.course-select {
  width: 220px;
}

.paper-layout {
  display: grid;
  grid-template-columns: 340px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
  margin-bottom: 16px;
}

@media (max-width: 1000px) {
  .paper-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.section-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 600;
  color: var(--kt-text-secondary);
  margin: 6px 0 10px;
}

.quota-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 14px;
}

.quota-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border: 1px solid var(--kt-border);
  border-radius: 9px;
  background: #fbfcfe;
}

.quota-label {
  font-size: 12.5px;
  color: var(--kt-text-secondary);
}

.presets {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
}

.generate-btn {
  width: 100%;
}

.generate-error {
  margin-top: 16px;
}

.result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.result-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.generated-list {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 520px;
  overflow-y: auto;
  padding-right: 4px;
}

.generated-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  background: #fbfcfe;
}

.generated-item__index {
  width: 24px;
  height: 24px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 7px;
  background: #eef3ff;
  color: var(--kt-primary);
  font-size: 12px;
  font-weight: 600;
}

.generated-item__body {
  flex: 1;
  min-width: 0;
}

.generated-item__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11.5px;
}

.generated-item__stem {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.7;
}

.papers-section {
  margin-bottom: 24px;
}

.score-hint {
  margin-left: 12px;
  font-size: 12px;
}

.full {
  width: 100%;
}
</style>
