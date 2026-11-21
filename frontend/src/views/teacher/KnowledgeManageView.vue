<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import {
  courseApi,
  type CourseDetail,
  type KnowledgeNode,
  type PrerequisiteRef,
} from '@/api'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const route = useRoute()
const router = useRouter()
const courseId = computed(() => String(route.params.courseId))

const loading = ref(true)
const error = ref('')
const course = ref<CourseDetail | null>(null)
const tree = ref<KnowledgeNode[]>([])
const selected = ref<KnowledgeNode | null>(null)

const prerequisites = ref<PrerequisiteRef[]>([])
const prerequisiteLoading = ref(false)

const nodeVisible = ref(false)
const nodeRef = ref<FormInstance>()
const saving = ref(false)
const editingId = ref<string | null>(null)
const nodeForm = reactive({
  code: '',
  name: '',
  description: '',
  parent_id: '',
  sort_order: 0,
})
const nodeRules: FormRules = {
  code: [{ required: true, message: '请输入知识点编码', trigger: 'blur' }],
  name: [{ required: true, message: '请输入知识点名称', trigger: 'blur' }],
}

const prerequisiteVisible = ref(false)
const prerequisiteId = ref('')
const prerequisiteSaving = ref(false)
/** 成环时后端返回的闭合路径，已映射为知识点名称；空数组表示无错误 */
const cyclePath = ref<string[]>([])

interface FlatOption {
  id: string
  label: string
}

function walkTree(nodes: KnowledgeNode[], depth: number, rows: FlatOption[] = []): FlatOption[] {
  nodes.forEach((node) => {
    rows.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
    walkTree(node.children, depth + 1, rows)
  })
  return rows
}

const flatOptions = computed(() => walkTree(tree.value, 0))

const nameById = computed(() => {
  const map = new Map<string, string>()
  const walk = (nodes: KnowledgeNode[]): void => {
    nodes.forEach((node) => {
      map.set(node.id, node.name)
      walk(node.children)
    })
  }
  walk(tree.value)
  return map
})

function findNode(nodes: KnowledgeNode[], id: string): KnowledgeNode | null {
  for (const node of nodes) {
    if (node.id === id) return node
    const found = findNode(node.children, id)
    if (found) return found
  }
  return null
}

function descendantIds(node: KnowledgeNode): Set<string> {
  const ids = new Set<string>()
  const walk = (item: KnowledgeNode): void => {
    item.children.forEach((child) => {
      ids.add(child.id)
      walk(child)
    })
  }
  walk(node)
  return ids
}

/** 编辑时不能把节点挂到自身或自身后代；后端仍会二次校验 */
const parentOptions = computed(() => {
  if (!editingId.value) return flatOptions.value
  const current = findNode(tree.value, editingId.value)
  if (!current) return flatOptions.value
  const excluded = descendantIds(current)
  excluded.add(current.id)
  return flatOptions.value.filter((option) => !excluded.has(option.id))
})

function pointName(id: string): string {
  return nameById.value.get(id) ?? id
}

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

async function loadPrerequisites(id: string): Promise<void> {
  prerequisiteLoading.value = true
  try {
    const data = await courseApi.prerequisites(id)
    if (selected.value?.id === id) prerequisites.value = data.items
  } catch (err) {
    if (selected.value?.id === id) prerequisites.value = []
    showError(err, '前驱知识点加载失败')
  } finally {
    prerequisiteLoading.value = false
  }
}

function selectNode(node: KnowledgeNode | null): void {
  selected.value = node
  prerequisites.value = []
  if (node) void loadPrerequisites(node.id)
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [detail, treeData] = await Promise.all([
      courseApi.detail(courseId.value),
      courseApi.tree(courseId.value),
    ])
    course.value = detail
    tree.value = treeData.nodes
    const keep = selected.value ? findNode(treeData.nodes, selected.value.id) : null
    selectNode(keep ?? treeData.nodes[0] ?? null)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '知识点加载失败'
  } finally {
    loading.value = false
  }
}

function nextSortOrder(parentId: string | null): number {
  const siblings = parentId ? (findNode(tree.value, parentId)?.children ?? []) : tree.value
  return siblings.reduce((max, node) => Math.max(max, node.sort_order), 0) + 10
}

function openCreate(parent?: KnowledgeNode): void {
  editingId.value = null
  nodeForm.code = ''
  nodeForm.name = ''
  nodeForm.description = ''
  nodeForm.parent_id = parent?.id ?? ''
  nodeForm.sort_order = nextSortOrder(parent?.id ?? null)
  nodeVisible.value = true
}

function openEdit(node: KnowledgeNode): void {
  editingId.value = node.id
  nodeForm.code = node.code
  nodeForm.name = node.name
  nodeForm.description = node.description
  nodeForm.parent_id = node.parent_id ?? ''
  nodeForm.sort_order = node.sort_order
  nodeVisible.value = true
}

async function submitNode(): Promise<void> {
  const valid = await nodeRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  const parentId = nodeForm.parent_id || null
  try {
    if (editingId.value) {
      await courseApi.updatePoint(editingId.value, {
        name: nodeForm.name.trim(),
        description: nodeForm.description,
        sort_order: nodeForm.sort_order,
        parent_id: parentId,
      })
      ElMessage.success('知识点已更新')
    } else {
      await courseApi.createPoint({
        course_id: courseId.value,
        code: nodeForm.code.trim(),
        name: nodeForm.name.trim(),
        description: nodeForm.description,
        sort_order: nodeForm.sort_order,
        parent_id: parentId,
      })
      ElMessage.success('知识点已创建')
    }
    nodeVisible.value = false
    await load()
  } catch (err) {
    showError(err, '保存失败')
  } finally {
    saving.value = false
  }
}

async function removeNode(node: KnowledgeNode): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除「${node.name}」前会检查子节点、题目（含软删）、学习历史与推荐引用；被引用时删除会被拒绝，且不会级联清理。确认继续？`,
      '删除知识点',
      { type: 'warning', confirmButtonText: '删除' },
    )
  } catch {
    return
  }
  try {
    await courseApi.deletePoint(node.id)
    ElMessage.success('已删除')
    if (selected.value?.id === node.id) selected.value = null
    await load()
  } catch (err) {
    showError(err, '删除失败')
  }
}

function openPrerequisite(node: KnowledgeNode): void {
  selected.value = node
  prerequisiteId.value = ''
  cyclePath.value = []
  prerequisiteVisible.value = true
  void loadPrerequisites(node.id)
}

async function submitPrerequisite(): Promise<void> {
  if (!selected.value) return
  if (!prerequisiteId.value) {
    ElMessage.warning('请选择前驱知识点')
    return
  }
  prerequisiteSaving.value = true
  cyclePath.value = []
  try {
    await courseApi.addPrerequisite(courseId.value, selected.value.id, prerequisiteId.value)
    ElMessage.success('前驱关系已建立')
    prerequisiteVisible.value = false
    await loadPrerequisites(selected.value.id)
  } catch (err) {
    const m2 = m2ErrorOf(err)
    if (m2?.code === 'prerequisite_cycle' && m2.details.cycle_path?.length) {
      cyclePath.value = m2.details.cycle_path.map(pointName)
      ElMessage.error('添加后形成循环依赖')
      return
    }
    showError(err, '建立失败')
  } finally {
    prerequisiteSaving.value = false
  }
}

function onSelect(node: unknown): void {
  selectNode(node as KnowledgeNode)
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader
      title="知识点维护"
      :subtitle="course ? `${course.name}（${course.code}）· 共 ${course.knowledge_point_count} 个知识点` : '维护知识点树与前驱关系'"
      back
    >
      <template #actions>
        <el-button @click="router.push(`/courses/${courseId}`)">查看课程</el-button>
        <el-button type="primary" @click="openCreate()">
          <el-icon><Plus /></el-icon>新增知识点
        </el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <div class="knowledge-layout">
        <section class="kt-card kt-card--pad">
          <div class="kt-section-title">知识点树</div>
          <el-empty v-if="!tree.length" description="还没有知识点，先新增根节点" :image-size="80" />
          <el-tree
            v-else
            :data="tree"
            node-key="id"
            default-expand-all
            :expand-on-click-node="false"
            :current-node-key="selected?.id"
            highlight-current
            @node-click="onSelect"
          >
            <template #default="{ data }">
              <div class="kp-row">
                <span class="kp-row__name">{{ data.name }}</span>
                <span class="kp-row__code kt-mono">{{ data.code }}</span>
                <span class="kp-row__actions">
                  <el-button text size="small" @click.stop="openCreate(data)">加子节点</el-button>
                  <el-button text size="small" @click.stop="openEdit(data)">编辑</el-button>
                  <el-button text size="small" @click.stop="openPrerequisite(data)">前驱</el-button>
                  <el-button text size="small" type="danger" @click.stop="removeNode(data)">删除</el-button>
                </span>
              </div>
            </template>
          </el-tree>
        </section>

        <aside class="knowledge-side">
          <div v-if="selected" class="kt-card kt-card--pad">
            <div class="kt-section-title">节点详情</div>
            <h3 class="node-title">{{ selected.name }}</h3>
            <p class="node-desc">{{ selected.description || '暂无说明' }}</p>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="编码">
                <span class="kt-mono">{{ selected.code }}</span>
              </el-descriptions-item>
              <el-descriptions-item label="排序">{{ selected.sort_order }}</el-descriptions-item>
              <el-descriptions-item label="子节点">{{ selected.children.length }}</el-descriptions-item>
            </el-descriptions>

            <div class="node-block">
              <div class="node-block__title">直接前驱知识点</div>
              <el-skeleton v-if="prerequisiteLoading" :rows="1" animated />
              <el-empty v-else-if="!prerequisites.length" description="没有设置前驱" :image-size="50" />
              <div v-else class="prereq-list">
                <el-tag v-for="item in prerequisites" :key="item.id" size="small" effect="plain">
                  {{ item.name }}
                  <span class="prereq-code kt-mono">{{ item.code }}</span>
                </el-tag>
              </div>
              <el-button size="small" class="node-block__add" @click="openPrerequisite(selected)">
                添加前驱
              </el-button>
            </div>

            <el-alert
              class="node-alert"
              type="info"
              :closable="false"
              show-icon
              title="父子关系 ≠ 前驱关系"
              description="parent_id 表达层级归属，用于树形展示；前驱表达学习顺序依赖，用于推荐解锁与闭包计算。二者不能互相替代。"
            />
          </div>

          <div class="kt-card kt-card--pad">
            <div class="kt-section-title">维护规则</div>
            <ul class="rules">
              <li>知识点编码在课程内唯一，创建后不可修改。</li>
              <li>父节点必须同课程，移动后不得形成树环。</li>
              <li>前驱关系不允许跨课程、不允许自环、不允许成环。</li>
              <li>删除前检查子节点、题目（含软删）、学习历史与推荐引用，被引用时拒绝并列出类型与数量。</li>
              <li>本轮接口不接掌握度，mastery 为 null 表示暂无数据。</li>
            </ul>
          </div>
        </aside>
      </div>
    </AsyncState>

    <el-dialog v-model="nodeVisible" :title="editingId ? '编辑知识点' : '新增知识点'" width="480px">
      <el-form ref="nodeRef" :model="nodeForm" :rules="nodeRules" label-width="90px">
        <el-form-item label="父知识点">
          <el-select v-model="nodeForm.parent_id" placeholder="作为根节点" clearable class="full" filterable>
            <el-option v-for="item in parentOptions" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
          <p v-if="editingId" class="field-hint kt-muted">移动父节点会校验同课与树环；选择根节点即移出当前层级。</p>
        </el-form-item>
        <el-form-item label="编码" prop="code">
          <el-input v-model="nodeForm.code" placeholder="LINEAR" :disabled="Boolean(editingId)" />
        </el-form-item>
        <el-form-item label="名称" prop="name">
          <el-input v-model="nodeForm.name" placeholder="一元一次方程" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="nodeForm.description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="nodeForm.sort_order" :min="0" :step="10" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="nodeVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitNode">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="prerequisiteVisible" title="添加前驱知识点" width="460px">
      <p class="kt-secondary dialog-hint">
        为「{{ selected?.name }}」添加一个必须先掌握的知识点。系统会检测成环并拒绝。
      </p>
      <el-alert
        v-if="cyclePath.length"
        class="cycle-alert"
        type="error"
        :closable="false"
        show-icon
        title="检测到循环依赖"
        :description="`添加后将形成环：${cyclePath.join(' → ')}。请更换前驱知识点。`"
      />
      <el-select v-model="prerequisiteId" placeholder="选择前驱知识点" class="full" filterable>
        <el-option
          v-for="item in flatOptions.filter((option) => option.id !== selected?.id)"
          :key="item.id"
          :label="item.label"
          :value="item.id"
        />
      </el-select>
      <template #footer>
        <el-button @click="prerequisiteVisible = false">取消</el-button>
        <el-button type="primary" :loading="prerequisiteSaving" @click="submitPrerequisite">添加</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.knowledge-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(320px, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1000px) {
  .knowledge-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.kp-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding-right: 6px;
}

.kp-row__name {
  font-size: 13.5px;
}

.kp-row__code {
  font-size: 11px;
  color: var(--kt-text-muted);
  background: #f2f5fa;
  padding: 1px 6px;
  border-radius: 5px;
}

.kp-row__actions {
  margin-left: auto;
  display: flex;
  gap: 0;
  opacity: 0;
  transition: opacity 0.15s ease;
}

.kp-row:hover .kp-row__actions {
  opacity: 1;
}

.knowledge-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.node-title {
  font-size: 16px;
}

.node-desc {
  margin: 6px 0 14px;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--kt-text-secondary);
}

.node-block {
  margin-top: 16px;
}

.node-block__title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--kt-text-secondary);
  margin-bottom: 8px;
}

.prereq-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.prereq-code {
  margin-left: 4px;
  font-size: 10px;
  opacity: 0.7;
}

.node-block__add {
  margin-top: 10px;
  width: 100%;
}

.node-alert {
  margin-top: 16px;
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

.dialog-hint {
  margin: 0 0 12px;
  font-size: 12.5px;
  line-height: 1.7;
}

.cycle-alert {
  margin-bottom: 12px;
}

.field-hint {
  margin: 4px 0 0;
  font-size: 11.5px;
  line-height: 1.5;
}

.full {
  width: 100%;
}
</style>
