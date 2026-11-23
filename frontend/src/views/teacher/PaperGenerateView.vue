<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  courseApi,
  questionApi,
  type Course,
  type GeneratedQuestion,
  type KnowledgeNode,
} from '@/api'
import { questionTypeLabel } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

/**
 * 组卷（BR-07～11 / C-03）：
 * - 每个知识点一组配额，不再共用一组「选中知识点」的模糊配额；
 * - 选中节点包含自身及后代；禁止同时配置祖先与后代；
 * - 任一组无解即整卷失败（200 + conflict_reason），不部分生成；
 * - 保存只提交整卷总分，每题分值由后端均摊（C-02）。
 */

interface QuotaGroup {
  key: number
  knowledge_id: string
  quotas: { difficulty: number; count: number }[]
}

interface GeneratedRow {
  question: GeneratedQuestion
  knowledge_name: string
}

const loading = ref(true)
const error = ref('')
const courses = ref<Course[]>([])
const tree = ref<KnowledgeNode[]>([])
const courseId = ref('')

const groups = ref<QuotaGroup[]>([])
const generating = ref(false)
const generateError = ref('')
const generated = ref<GeneratedRow[]>([])

const saveVisible = ref(false)
const saving = ref(false)
const saveForm = reactive({ title: '', total_score: 100 })

let groupSeed = 0

const knowledgeOptions = computed(() => {
  const rows: { id: string; label: string; parentId: string | null }[] = []
  const walk = (nodes: KnowledgeNode[], depth: number, parentId: string | null): void => {
    nodes.forEach((node) => {
      rows.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}`, parentId })
      walk(node.children, depth + 1, node.id)
    })
  }
  walk(tree.value, 0, null)
  return rows
})

const parentMap = computed(() => {
  const map = new Map<string, string | null>()
  knowledgeOptions.value.forEach((option) => map.set(option.id, option.parentId))
  return map
})

function ancestorsOf(id: string): string[] {
  const result: string[] = []
  let current = parentMap.value.get(id) ?? null
  while (current) {
    result.push(current)
    current = parentMap.value.get(current) ?? null
  }
  return result
}

function nameOf(id: string): string {
  return knowledgeOptions.value.find((option) => option.id === id)?.label.trim() ?? id
}

function newGroup(): QuotaGroup {
  groupSeed += 1
  return {
    key: groupSeed,
    knowledge_id: '',
    quotas: [
      { difficulty: 1, count: 1 },
      { difficulty: 2, count: 1 },
      { difficulty: 3, count: 0 },
      { difficulty: 4, count: 0 },
      { difficulty: 5, count: 0 },
    ],
  }
}

const groupTotal = computed(() =>
  groups.value.reduce(
    (sum, group) => sum + group.quotas.reduce((inner, quota) => inner + Number(quota.count || 0), 0),
    0,
  ),
)

/** 添加分组时排除已被其它分组占用的祖先/后代（BR-08） */
function canSelect(knowledgeId: string, currentKey: number): boolean {
  return groups.value
    .filter((group) => group.key !== currentKey && group.knowledge_id)
    .every((group) => {
      const used = group.knowledge_id
      return (
        used !== knowledgeId &&
        !ancestorsOf(knowledgeId).includes(used) &&
        !ancestorsOf(used).includes(knowledgeId)
      )
    })
}

function addGroup(): void {
  groups.value.push(newGroup())
}

function removeGroup(key: number): void {
  groups.value = groups.value.filter((group) => group.key !== key)
  if (!groups.value.length) groups.value.push(newGroup())
}

function onSelectKnowledge(group: QuotaGroup, value: string): void {
  if (value && !canSelect(value, group.key)) {
    ElMessage.error('该知识点与已配置的分组存在祖先/后代关系（BR-08），请先移除重叠分组')
    return
  }
  group.knowledge_id = value
  generated.value = []
  generateError.value = ''
}

async function loadCourses(): Promise<void> {
  const result = await courseApi.list({ page: 1, page_size: 50 })
  courses.value = result.items
  if (!courseId.value && result.items.length) courseId.value = result.items[0].id
}

async function loadTree(): Promise<void> {
  const data = courseId.value ? await courseApi.tree(courseId.value) : null
  tree.value = data?.nodes ?? []
}

async function generate(): Promise<void> {
  const usable = groups.value.filter((group) => group.knowledge_id)
  if (!usable.length) {
    ElMessage.warning('请先选择知识点')
    return
  }
  const empty = usable.find((group) =>
    group.quotas.every((quota) => Number(quota.count || 0) === 0),
  )
  if (empty) {
    ElMessage.warning(`请为「${nameOf(empty.knowledge_id)}」设置至少一个难度配额`)
    return
  }

  generating.value = true
  generateError.value = ''
  generated.value = []
  try {
    const rows: GeneratedRow[] = []
    for (const group of usable) {
      const quotas = group.quotas
        .filter((quota) => Number(quota.count || 0) > 0)
        .map((quota) => ({ difficulty: quota.difficulty, count: Number(quota.count) }))
      const result = await questionApi.generate(group.knowledge_id, quotas)
      if (result.conflict_reason) {
        // BR-11：任一组无解 → 整卷不生成，不保留前面的部分结果
        generated.value = []
        generateError.value = `「${nameOf(group.knowledge_id)}」：${result.conflict_reason}`
        return
      }
      rows.push(
        ...result.questions.map((question) => ({
          question,
          knowledge_name: nameOf(group.knowledge_id),
        })),
      )
    }
    generated.value = rows
    if (!rows.length) generateError.value = '组卷结果为空，请检查配额'
  } catch (err) {
    generated.value = []
    generateError.value = err instanceof Error ? err.message : '组卷失败'
  } finally {
    generating.value = false
  }
}

function removeQuestion(questionId: string): void {
  generated.value = generated.value.filter((row) => row.question.id !== questionId)
}

function openSave(): void {
  if (!generated.value.length) {
    ElMessage.warning('先生成题目')
    return
  }
  saveForm.title = `${new Date().toLocaleDateString('zh-CN')} 自动组卷`
  saveForm.total_score = generated.value.length * 10
  saveVisible.value = true
}

async function savePaper(): Promise<void> {
  if (!saveForm.title.trim()) {
    ElMessage.warning('请填写试卷标题')
    return
  }
  saving.value = true
  try {
    const paper = await questionApi.savePaper({
      title: saveForm.title.trim(),
      question_ids: generated.value.map((row) => row.question.id),
      total_score: Number(saveForm.total_score),
    })
    ElMessage.success(`已保存草稿「${paper.title}」：${paper.question_count} 题 / ${paper.total_score} 分`)
    saveVisible.value = false
    generated.value = []
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

watch(courseId, async () => {
  groups.value = [newGroup()]
  generated.value = []
  generateError.value = ''
  await loadTree()
})

async function init(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    await loadCourses()
    await loadTree()
    groups.value = [newGroup()]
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
    <PageHeader
      title="组卷与试卷"
      subtitle="按知识点分组配置难度配额：每组只抽该知识点（含后代）的已发布题，整卷无重复。任一组无解则整卷不生成。"
    >
      <template #actions>
        <el-select v-model="courseId" class="course-select">
          <el-option v-for="course in courses" :key="course.id" :label="course.name" :value="course.id" />
        </el-select>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="init">
      <el-alert
        class="freeze-alert"
        type="warning"
        :closable="false"
        show-icon
        title="保存只生成草稿；发布流程（BR-12～16）尚未交付"
      >
        后端暂无「发布到教学班 / 题目版本快照」接口。本页可以组卷并保存草稿，
        发布按钮不可用，避免把未交付流程当作已完成。
      </el-alert>

      <div class="paper-layout">
        <section class="kt-card kt-card--pad">
          <div class="section-label">
            知识点分组
            <span class="kt-muted">合计 {{ groupTotal }} 题</span>
          </div>

          <div class="group-list">
            <div v-for="group in groups" :key="group.key" class="group-card">
              <div class="group-head">
                <el-select
                  :model-value="group.knowledge_id"
                  placeholder="选择知识点"
                  filterable
                  class="group-select"
                  @update:model-value="(value: string) => onSelectKnowledge(group, value)"
                >
                  <el-option
                    v-for="option in knowledgeOptions"
                    :key="option.id"
                    :label="option.label"
                    :value="option.id"
                    :disabled="!canSelect(option.id, group.key)"
                  />
                </el-select>
                <span class="kt-muted group-subtotal">
                  {{ group.quotas.reduce((sum, quota) => sum + Number(quota.count || 0), 0) }} 题
                </span>
                <el-button text type="danger" size="small" @click="removeGroup(group.key)">移除</el-button>
              </div>

              <div class="quota-list">
                <div v-for="quota in group.quotas" :key="quota.difficulty" class="quota-row">
                  <span class="quota-label">难度 {{ quota.difficulty }}</span>
                  <el-input-number v-model="quota.count" :min="0" :max="20" size="small" />
                </div>
              </div>
            </div>
          </div>

          <el-button class="add-group" @click="addGroup">+ 添加知识点分组</el-button>

          <el-alert
            v-if="generateError"
            type="error"
            :closable="false"
            show-icon
            class="generate-error"
            title="整卷未生成"
            :description="`${generateError} 建议：放宽该组难度配额或先补齐题库；系统不会返回部分结果。`"
          />

          <el-button type="primary" class="generate-btn" :loading="generating" @click="generate">
            <el-icon><MagicStick /></el-icon>生成整卷
          </el-button>
        </section>

        <section class="kt-card kt-card--pad">
          <div class="result-head">
            <div class="kt-section-title">组卷结果</div>
            <div v-if="generated.length" class="result-meta">
              <el-tag size="small" type="success">{{ generated.length }} 题</el-tag>
              <el-button size="small" type="primary" @click="openSave">保存草稿</el-button>
            </div>
          </div>

          <el-empty v-if="!generated.length" description="设置分组与配额后点击「生成整卷」" :image-size="90" />
          <div v-else class="generated-list">
            <div v-for="(row, index) in generated" :key="row.question.id" class="generated-item">
              <span class="generated-item__index">{{ index + 1 }}</span>
              <div class="generated-item__body">
                <div class="generated-item__meta">
                  <QuestionTypeTag :type="row.question.question_type" />
                  <el-tag size="small" effect="plain" type="info">{{ row.knowledge_name }}</el-tag>
                  <el-tag size="small" effect="plain">难度 {{ row.question.difficulty }}</el-tag>
                  <span class="kt-muted">{{ questionTypeLabel[row.question.question_type] }}</span>
                </div>
                <p class="generated-item__stem">{{ row.question.stem }}</p>
              </div>
              <el-button text size="small" type="danger" @click="removeQuestion(row.question.id)">移除</el-button>
            </div>
          </div>
        </section>
      </div>
    </AsyncState>

    <el-dialog v-model="saveVisible" title="保存试卷草稿" width="440px">
      <el-form label-position="top">
        <el-form-item label="试卷标题">
          <el-input v-model="saveForm.title" placeholder="例如：一元一次方程 · 单元测" />
        </el-form-item>
        <el-form-item label="整卷总分（每题分值由后端均摊）">
          <el-input-number v-model="saveForm.total_score" :min="1" :max="1000" />
          <span class="kt-muted score-hint">{{ generated.length }} 题，约 {{ (saveForm.total_score / Math.max(1, generated.length)).toFixed(1) }} 分/题</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="saveVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="savePaper">保存草稿</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.course-select {
  width: 220px;
}

.freeze-alert {
  margin-bottom: 16px;
}

.paper-layout {
  display: grid;
  grid-template-columns: 380px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1100px) {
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
  margin-bottom: 12px;
}

.group-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.group-card {
  padding: 12px;
  border: 1px solid var(--kt-border);
  border-radius: 11px;
  background: #fbfcfe;
}

.group-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.group-select {
  flex: 1;
}

.group-subtotal {
  font-size: 11.5px;
  white-space: nowrap;
}

.quota-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.quota-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: var(--kt-text-secondary);
}

.add-group {
  width: 100%;
  margin-top: 10px;
}

.generate-error {
  margin-top: 14px;
}

.generate-btn {
  width: 100%;
  margin-top: 14px;
}

.result-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.result-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.generated-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 560px;
  overflow-y: auto;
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

.score-hint {
  margin-left: 12px;
  font-size: 12px;
}
</style>
