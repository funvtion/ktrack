<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  classApi,
  courseApi,
  publicationApi,
  testDraftApi,
  type ClassGroup,
  type Course,
  type DraftDiff,
  type DraftPreviewResult,
  type KnowledgeNode,
  type QuotaGroup,
  type TestDraftDetail,
  type TestDraftSummary,
} from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

interface EditorItem {
  item_id?: string
  source_question_id: string
  expected_content_hash: string
  question_type: string
  stem: string
  options: { choices: string[] } | null
  difficulty: number
  score: string
  position: number
}

const courses = ref<Course[]>([])
const courseId = ref('')
const status = ref('draft')
const drafts = ref<TestDraftSummary[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const error = ref('')

const flatPoints = ref<{ id: string; label: string }[]>([])
const editorVisible = ref(false)
const editing = ref<TestDraftDetail | null>(null)
const saving = ref(false)
const previewing = ref(false)
const preview = ref<DraftPreviewResult | null>(null)
const items = ref<EditorItem[]>([])
const title = ref('')
const groups = ref<QuotaGroup[]>([])

const diffVisible = ref(false)
const diffLoading = ref(false)
const diff = ref<DraftDiff | null>(null)

const publishVisible = ref(false)
const classes = ref<ClassGroup[]>([])
const selectedClassIds = ref<string[]>([])
const publishing = ref(false)

const editorTitle = computed(() => (editing.value ? '编辑草稿' : '新建草稿'))

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

function flatten(nodes: KnowledgeNode[], depth = 0): { id: string; label: string }[] {
  const result: { id: string; label: string }[] = []
  nodes.forEach((node) => {
    result.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
    result.push(...flatten(node.children, depth + 1))
  })
  return result
}

async function loadCourses(): Promise<void> {
  try {
    const data = await courseApi.list({ page: 1, page_size: 100 })
    courses.value = data.items
    courseId.value = data.items[0]?.id ?? ''
  } catch (err) {
    showError(err, '课程加载失败')
  }
}

async function loadPoints(): Promise<void> {
  if (!courseId.value) {
    flatPoints.value = []
    return
  }
  try {
    flatPoints.value = flatten((await courseApi.tree(courseId.value)).nodes)
  } catch (err) {
    showError(err, '知识点加载失败')
  }
}

async function loadDrafts(): Promise<void> {
  if (!courseId.value) return
  loading.value = true
  error.value = ''
  try {
    const data = await testDraftApi.list({
      course_id: courseId.value,
      status: status.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    drafts.value = data.items
    total.value = data.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '草稿列表加载失败'
  } finally {
    loading.value = false
  }
}

function blankGroups(): QuotaGroup[] {
  return [{ knowledge_point_id: '', quotas: [{ difficulty: 1, count: 1 }] }]
}

function resetEditor(): void {
  editing.value = null
  preview.value = null
  items.value = []
  title.value = ''
  groups.value = blankGroups()
  diff.value = null
}

function openCreate(): void {
  resetEditor()
  editorVisible.value = true
}

async function openDraft(row: TestDraftSummary): Promise<void> {
  try {
    const detail = await testDraftApi.detail(row.id)
    editing.value = detail
    title.value = detail.title
    groups.value = detail.quota_spec?.groups?.length
      ? (JSON.parse(JSON.stringify(detail.quota_spec.groups)) as QuotaGroup[])
      : blankGroups()
    items.value = detail.items.map((item) => ({
      item_id: item.item_id,
      source_question_id: item.source_question_id,
      expected_content_hash: item.base_content_hash,
      question_type: item.question_type,
      stem: item.stem,
      options: item.options,
      difficulty: item.difficulty,
      score: item.score,
      position: item.position,
    }))
    preview.value = null
    editorVisible.value = true
  } catch (err) {
    showError(err, '草稿详情加载失败')
  }
}

function addGroup(): void {
  groups.value.push({ knowledge_point_id: '', quotas: [{ difficulty: 1, count: 1 }] })
}

function removeGroup(index: number): void {
  groups.value.splice(index, 1)
}

function addQuota(group: QuotaGroup): void {
  group.quotas.push({ difficulty: 1, count: 1 })
}

function removeQuota(group: QuotaGroup, index: number): void {
  group.quotas.splice(index, 1)
}

function quotaSpec(): { groups: QuotaGroup[] } {
  return {
    groups: groups.value.map((group) => ({
      knowledge_point_id: group.knowledge_point_id,
      quotas: group.quotas.map((quota) => ({ difficulty: quota.difficulty, count: quota.count })),
    })),
  }
}

async function runPreview(): Promise<void> {
  if (!courseId.value) return
  if (groups.value.some((group) => !group.knowledge_point_id)) {
    ElMessage.warning('每个分组都要选择知识点')
    return
  }
  previewing.value = true
  try {
    preview.value = await testDraftApi.preview({ course_id: courseId.value, quota_spec: quotaSpec() })
    items.value = preview.value.items.map((item, index) => ({
      source_question_id: item.source_question_id,
      expected_content_hash: item.content_hash,
      question_type: item.question_type,
      stem: item.stem,
      options: item.options,
      difficulty: item.difficulty,
      score: '5.00',
      position: index + 1,
    }))
  } catch (err) {
    showError(err, '预览失败')
  } finally {
    previewing.value = false
  }
}

function removeItem(index: number): void {
  items.value.splice(index, 1)
  items.value.forEach((item, idx) => {
    item.position = idx + 1
  })
}

async function saveDraft(): Promise<void> {
  if (!courseId.value || !title.value.trim()) {
    ElMessage.warning('请填写课程与标题')
    return
  }
  if (!items.value.length) {
    ElMessage.warning('请先预览并确认题目')
    return
  }
  saving.value = true
  const payload = {
    title: title.value.trim(),
    quota_spec: quotaSpec(),
    items: items.value.map((item) => ({
      source_question_id: item.source_question_id,
      expected_content_hash: item.expected_content_hash,
      score: item.score,
    })),
  }
  try {
    if (editing.value) {
      editing.value = await testDraftApi.update(editing.value.id, {
        ...payload,
        expected_revision: editing.value.revision,
      })
      ElMessage.success('草稿已保存')
    } else {
      editing.value = await testDraftApi.create({ course_id: courseId.value, ...payload })
      ElMessage.success('草稿已创建')
    }
    await loadDrafts()
  } catch (err) {
    showError(err, '保存草稿失败')
  } finally {
    saving.value = false
  }
}

async function deleteDraft(row: TestDraftSummary): Promise<void> {
  try {
    await ElMessageBox.confirm(`删除草稿「${row.title}」？已发布草稿不可删除。`, '删除草稿', {
      type: 'warning',
      confirmButtonText: '删除',
    })
  } catch {
    return
  }
  try {
    await testDraftApi.remove(row.id)
    ElMessage.success('已删除')
    await loadDrafts()
  } catch (err) {
    showError(err, '删除失败')
  }
}

async function openDiff(): Promise<void> {
  if (!editing.value) {
    ElMessage.warning('请先保存草稿')
    return
  }
  diffVisible.value = true
  diffLoading.value = true
  diff.value = null
  try {
    diff.value = await testDraftApi.diff(editing.value.id)
  } catch (err) {
    showError(err, '差异加载失败')
  } finally {
    diffLoading.value = false
  }
}

async function refreshDiff(): Promise<void> {
  if (!editing.value || !diff.value) return
  try {
    const result = await testDraftApi.sync(editing.value.id, {
      expected_revision: editing.value.revision,
      resolution: 'refresh',
      item_ids: diff.value.items.filter((item) => item.kind !== 'unchanged').map((item) => item.item_id),
    })
    ElMessage.success(`已刷新 ${result.affected_count} 项`)
    diffVisible.value = false
    await openDraft(editing.value as unknown as TestDraftSummary)
  } catch (err) {
    showError(err, '刷新差异失败')
  }
}

async function openPublish(): Promise<void> {
  if (!editing.value) {
    ElMessage.warning('请先保存草稿')
    return
  }
  try {
    classes.value = await classApi.list(courseId.value)
    selectedClassIds.value = []
    publishVisible.value = true
  } catch (err) {
    showError(err, '班级加载失败')
  }
}

async function publish(): Promise<void> {
  if (!editing.value || !selectedClassIds.value.length) {
    ElMessage.warning('请选择目标班级')
    return
  }
  publishing.value = true
  try {
    const result = await publicationApi.create({
      draft_id: editing.value.id,
      expected_revision: editing.value.revision,
      class_ids: selectedClassIds.value,
    })
    ElMessage.success(`发布成功：${title.value} v${result.version_no}`)
    publishVisible.value = false
    editorVisible.value = false
    await loadDrafts()
  } catch (err) {
    showError(err, '发布失败')
  } finally {
    publishing.value = false
  }
}

watch(courseId, () => {
  page.value = 1
  void loadPoints()
  void loadDrafts()
})

onMounted(async () => {
  await loadCourses()
  await loadPoints()
  await loadDrafts()
})
</script>

<template>
  <div class="kt-page">
    <PageHeader title="组卷草稿与发布" subtitle="按知识点分组配置难度配额，预览后保存草稿；发布前必须刷新题库差异，发布到多个本课授课班级，版本不可撤回或追加目标班。" />

    <div class="toolbar">
      <el-select v-model="courseId" class="toolbar__course" filterable>
        <el-option v-for="course in courses" :key="course.id" :label="`${course.code} · ${course.name}`" :value="course.id" />
      </el-select>
      <el-select v-model="status" class="toolbar__status" @change="() => { page = 1; loadDrafts() }">
        <el-option label="草稿" value="draft" />
        <el-option label="已发布" value="published" />
        <el-option label="全部" value="" />
      </el-select>
      <el-button @click="loadDrafts">刷新</el-button>
      <el-button type="primary" @click="openCreate">新建草稿</el-button>
      <span class="kt-muted toolbar__count">共 {{ total }} 份</span>
    </div>

    <AsyncState :loading="loading" :error="error" :empty="!drafts.length && !loading" empty-text="还没有草稿" @retry="loadDrafts">
      <el-table :data="drafts" stripe>
        <el-table-column prop="title" label="标题" min-width="220" />
        <el-table-column prop="status" label="状态" width="100" />
        <el-table-column prop="question_count" label="题数" width="80" />
        <el-table-column prop="total_score" label="总分" width="100" />
        <el-table-column prop="revision" label="Revision" width="100" />
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" @click="openDraft(row)">编辑</el-button>
            <el-button v-if="row.status === 'draft'" text type="danger" @click="deleteDraft(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </AsyncState>

    <div v-if="total > pageSize" class="pager">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="loadDrafts" />
    </div>

    <el-dialog v-model="editorVisible" :title="editorTitle" width="92%" top="4vh" destroy-on-close>
      <div class="editor">
        <div class="editor__head">
          <el-input v-model="title" placeholder="试卷标题" class="editor__title" />
          <el-button :loading="previewing" @click="runPreview">预览抽取</el-button>
          <el-button type="primary" :loading="saving" @click="saveDraft">保存草稿</el-button>
          <el-button v-if="editing" @click="openDiff">题库差异</el-button>
          <el-button v-if="editing" type="warning" @click="openPublish">发布到班级</el-button>
        </div>

        <div class="quota-block">
          <div class="section-title">知识点分组与难度配额</div>
          <div v-for="(group, groupIndex) in groups" :key="groupIndex" class="quota-group">
            <el-select v-model="group.knowledge_point_id" placeholder="选择知识点" class="quota-group__point" filterable>
              <el-option v-for="point in flatPoints" :key="point.id" :label="point.label" :value="point.id" />
            </el-select>
            <div class="quota-group__quotas">
              <div v-for="(quota, quotaIndex) in group.quotas" :key="quotaIndex" class="quota-row">
                <span>难度</span>
                <el-input-number v-model="quota.difficulty" :min="1" :max="5" size="small" />
                <span>数量</span>
                <el-input-number v-model="quota.count" :min="1" size="small" />
                <el-button text type="danger" size="small" @click="removeQuota(group, quotaIndex)">删除</el-button>
              </div>
            </div>
            <div class="quota-group__actions">
              <el-button text @click="addQuota(group)">加难度档</el-button>
              <el-button text type="danger" @click="removeGroup(groupIndex)">删分组</el-button>
            </div>
          </div>
          <el-button text @click="addGroup">+ 添加知识点分组</el-button>
        </div>

        <el-alert v-if="preview?.conflict_reason" type="warning" :closable="false" show-icon :title="preview.conflict_reason" />
        <el-table v-if="items.length" :data="items" stripe class="items-table">
          <el-table-column prop="position" label="#" width="50" />
          <el-table-column prop="stem" label="题干" min-width="320" show-overflow-tooltip />
          <el-table-column prop="question_type" label="题型" width="110" />
          <el-table-column prop="difficulty" label="难度" width="80" />
          <el-table-column label="分值" width="130">
            <template #default="{ row }"><el-input v-model="row.score" size="small" /></template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ $index }"><el-button text type="danger" @click="removeItem($index)">移除</el-button></template>
          </el-table-column>
        </el-table>
        <el-empty v-else description="先预览抽取，再确认题目并保存" :image-size="60" />
      </div>
    </el-dialog>

    <el-dialog v-model="diffVisible" title="草稿与题库差异" width="88%" top="5vh">
      <div v-loading="diffLoading">
        <el-alert
          v-if="diff"
          :type="diff.has_changes ? 'warning' : 'success'"
          :closable="false"
          show-icon
          :title="diff.has_changes ? '存在未处理差异：发布前必须刷新为当前题库内容，或移除/替换题目' : '草稿已与题库一致，可发布'"
        />
        <el-table v-if="diff" :data="diff.items" stripe class="diff-table">
          <el-table-column prop="position" label="#" width="50" />
          <el-table-column prop="kind" label="类型" width="110" />
          <el-table-column label="基准内容" min-width="260">
            <template #default="{ row }">
              <div class="diff-cell">
                <strong>{{ row.base?.stem }}</strong>
                <span class="kt-muted">{{ JSON.stringify(row.base?.correct_answer) }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="当前内容" min-width="260">
            <template #default="{ row }">
              <div class="diff-cell">
                <strong>{{ row.current?.stem }}</strong>
                <span class="kt-muted">{{ JSON.stringify(row.current?.correct_answer) }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="changed_fields" label="变化字段" width="180" />
        </el-table>
      </div>
      <template #footer>
        <el-button @click="diffVisible = false">关闭</el-button>
        <el-button v-if="diff?.has_changes" type="primary" @click="refreshDiff">刷新全部到当前题库</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="publishVisible" title="发布到班级" width="560px">
      <p class="kt-secondary">发布后内容与目标班固定，不可撤回、不可追加目标班；学生多班只对应同一个发布版本。</p>
      <el-checkbox-group v-model="selectedClassIds" class="class-list">
        <el-checkbox v-for="cls in classes" :key="cls.id" :value="cls.id">{{ cls.name }}</el-checkbox>
      </el-checkbox-group>
      <el-empty v-if="!classes.length" description="本课程还没有可发布班级" :image-size="50" />
      <template #footer>
        <el-button @click="publishVisible = false">取消</el-button>
        <el-button type="primary" :loading="publishing" @click="publish">确认发布</el-button>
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
  width: 120px;
}
.toolbar__count {
  margin-left: auto;
  font-size: 12.5px;
}
.editor__head {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 14px;
}
.editor__title {
  max-width: 360px;
}
.quota-block {
  margin-bottom: 16px;
}
.section-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
}
.quota-group {
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  padding: 10px 12px;
  margin-bottom: 8px;
}
.quota-group__point {
  width: 280px;
}
.quota-group__quotas {
  margin: 8px 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.quota-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
}
.quota-group__actions {
  display: flex;
  gap: 8px;
}
.items-table,
.diff-table {
  margin-top: 12px;
}
.diff-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 12px;
}
.class-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 10px;
}
.pager {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
</style>
