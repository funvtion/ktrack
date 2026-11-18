<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import {
  ApiError,
  courseApi,
  type Course,
  type KnowledgeNode,
  type KnowledgeSearchItem,
  type M2ErrorBody,
} from '@/api'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

/** 后端 M2 写接口稳定业务码 → 页面文案（backend/src/ktrack/api/prerequisites.py） */
const M2_ERROR_TEXT: Record<string, string> = {
  invalid_format: '请求参数格式不正确',
  unauthorized: '登录状态已失效，请重新登录',
  forbidden: '没有该课程的授课权限',
  missing_node: '知识点不存在或已被删除',
  cross_course: '不允许跨课程建立前驱关系',
  duplicate_relation: '该前驱关系已存在',
  prerequisite_cycle: '添加后形成循环依赖',
}

/** 从统一错误包络中取出 M2 业务错误；旧接口的 detail 字符串返回 null */
function m2ErrorOf(err: unknown): M2ErrorBody | null {
  if (!(err instanceof ApiError)) return null
  const body = (err.detail as { error?: M2ErrorBody } | null)?.error
  return body && typeof body.code === 'string' ? body : null
}

/**
 * 批量前驱写入的重复边会带 edge_index（0 起）：
 * 业务校验返回准确下标；DB 主键兜底冲突为 null，不能渲染成 0 或省略。
 */
function m2ErrorMessage(m2: M2ErrorBody): string {
  if (m2.code === 'duplicate_relation') {
    const index = m2.details.edge_index
    if (index === null) return '整批原子写入冲突，无法定位到具体边'
    if (typeof index === 'number') return `第 ${index + 1} 条前驱边已存在（下标 ${index}）`
  }
  return M2_ERROR_TEXT[m2.code] ?? m2.message
}

const route = useRoute()
const router = useRouter()
const courseId = computed(() => String(route.params.courseId))

const loading = ref(true)
const error = ref('')
const course = ref<Course | null>(null)
const tree = ref<KnowledgeNode[]>([])
const allPoints = ref<KnowledgeSearchItem[]>([])
const selected = ref<KnowledgeNode | null>(null)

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

const flatOptions = computed(() => {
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

const currentPrerequisites = computed(() => {
  if (!selected.value) return []
  const found = allPoints.value.find((point) => point.id === selected.value?.id)
  return found?.prerequisites ?? []
})

/** cycle_path 只带节点 ID，展示时换成名称；查不到时退回 ID 便于排查 */
function pointName(id: string): string {
  return allPoints.value.find((point) => point.id === id)?.name ?? id
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [detail, treeData, points] = await Promise.all([
      courseApi.detail(courseId.value),
      courseApi.tree(courseId.value),
      courseApi.search(''),
    ])
    course.value = detail
    tree.value = treeData
    allPoints.value = points
    if (!selected.value) selected.value = treeData[0] ?? null
  } catch (err) {
    error.value = err instanceof Error ? err.message : '知识点加载失败'
  } finally {
    loading.value = false
  }
}

function openCreate(parent?: KnowledgeNode): void {
  editingId.value = null
  nodeForm.code = ''
  nodeForm.name = ''
  nodeForm.description = ''
  nodeForm.parent_id = parent?.id ?? ''
  nodeForm.sort_order = 0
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
  try {
    if (editingId.value) {
      await courseApi.updatePoint(editingId.value, {
        name: nodeForm.name,
        description: nodeForm.description,
        sort_order: nodeForm.sort_order,
      })
      ElMessage.success('知识点已更新')
    } else {
      await courseApi.createPoint(courseId.value, {
        code: nodeForm.code,
        name: nodeForm.name,
        description: nodeForm.description,
        parent_id: nodeForm.parent_id || null,
        sort_order: nodeForm.sort_order,
      })
      ElMessage.success('知识点已创建')
    }
    nodeVisible.value = false
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function removeNode(node: KnowledgeNode): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除「${node.name}」前会检查是否被题目或子节点引用；被引用时删除会被拒绝。确认继续？`,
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
    ElMessage.error(err instanceof Error ? err.message : '删除失败')
  }
}

function openPrerequisite(node: KnowledgeNode): void {
  selected.value = node
  prerequisiteId.value = ''
  cyclePath.value = []
  prerequisiteVisible.value = true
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
    await load()
  } catch (err) {
    const m2 = m2ErrorOf(err)
    if (m2?.code === 'prerequisite_cycle' && m2.details?.cycle_path?.length) {
      cyclePath.value = m2.details.cycle_path.map(pointName)
      ElMessage.error(M2_ERROR_TEXT.prerequisite_cycle)
      return
    }
    ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : '建立失败')
  } finally {
    prerequisiteSaving.value = false
  }
}

function onSelect(node: unknown): void {
  selected.value = node as KnowledgeNode
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader
      title="知识点维护"
      :subtitle="course ? `${course.name}（${course.code}）· 共 ${course.knowledge_count} 个知识点` : '维护知识点树与前驱关系'"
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
              <div class="node-block__title">前驱知识点</div>
              <el-empty v-if="!currentPrerequisites.length" description="没有设置前驱" :image-size="50" />
              <div v-else class="prereq-list">
                <el-tag v-for="item in currentPrerequisites" :key="item.id" size="small" effect="plain">
                  {{ item.name }}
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
              <li>知识点编码在课程内唯一。</li>
              <li>前驱关系不允许跨课程、不允许自环、不允许成环。</li>
              <li>删除前会检查题目引用与子节点，被引用时拒绝并给出清单。</li>
              <li>含学生掌握度的显示只在学生视角出现，教师视角不显示。</li>
            </ul>
          </div>
        </aside>
      </div>
    </AsyncState>

    <el-dialog v-model="nodeVisible" :title="editingId ? '编辑知识点' : '新增知识点'" width="480px">
      <el-form ref="nodeRef" :model="nodeForm" :rules="nodeRules" label-width="90px">
        <el-form-item label="父知识点">
          <el-select v-model="nodeForm.parent_id" placeholder="作为根节点" clearable class="full" :disabled="Boolean(editingId)">
            <el-option v-for="item in flatOptions" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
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

.full {
  width: 100%;
}
</style>
