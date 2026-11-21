<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { classApi, courseApi, type Course } from '@/api'
import { useSessionStore } from '@/stores/session'
import { m2ErrorOf, m2ErrorMessage } from '@/utils/m2Error'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const session = useSessionStore()
const router = useRouter()

const loading = ref(true)
const error = ref('')
const keyword = ref('')
const page = ref(1)
const pageSize = ref(6)
const total = ref(0)
const courses = ref<Course[]>([])

const canManage = computed(() => session.hasRole('teacher', 'admin'))
const isStudent = computed(() => session.hasRole('student'))

function canEditCourse(course: Course): boolean {
  return session.hasRole('admin') || session.user?.id === course.owner_id
}

const createVisible = ref(false)
const createRef = ref<FormInstance>()
const creating = ref(false)
const createForm = reactive({ code: '', name: '', semester: '2026-fall' })
const createRules: FormRules = {
  code: [{ required: true, message: '请输入课程编码', trigger: 'blur' }],
  name: [{ required: true, message: '请输入课程名称', trigger: 'blur' }],
  semester: [{ required: true, message: '请输入学期', trigger: 'blur' }],
}

const editVisible = ref(false)
const editRef = ref<FormInstance>()
const editingId = ref('')
const editingCode = ref('')
const savingEdit = ref(false)
const editForm = reactive({ name: '', semester: '' })
const editRules: FormRules = {
  name: [{ required: true, message: '请输入课程名称', trigger: 'blur' }],
  semester: [{ required: true, message: '请输入学期', trigger: 'blur' }],
}

const joinVisible = ref(false)
const joinCode = ref('')
const joining = ref(false)

function showError(err: unknown, fallback: string): void {
  const m2 = m2ErrorOf(err)
  ElMessage.error(m2 ? m2ErrorMessage(m2) : err instanceof Error ? err.message : fallback)
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await courseApi.list({
      page: page.value,
      page_size: pageSize.value,
      q: keyword.value.trim() || undefined,
    })
    courses.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '课程加载失败'
  } finally {
    loading.value = false
  }
}

function search(): void {
  page.value = 1
  void load()
}

async function submitCreate(): Promise<void> {
  const valid = await createRef.value?.validate().catch(() => false)
  if (!valid) return
  creating.value = true
  try {
    await courseApi.create({ ...createForm })
    ElMessage.success('课程创建成功')
    createVisible.value = false
    createForm.code = ''
    createForm.name = ''
    await load()
  } catch (err) {
    showError(err, '创建失败')
  } finally {
    creating.value = false
  }
}

function openEdit(course: Course): void {
  editingId.value = course.id
  editingCode.value = course.code
  editForm.name = course.name
  editForm.semester = course.semester
  editVisible.value = true
}

async function submitEdit(): Promise<void> {
  const valid = await editRef.value?.validate().catch(() => false)
  if (!valid) return
  savingEdit.value = true
  try {
    await courseApi.update(editingId.value, { ...editForm })
    ElMessage.success('课程已更新')
    editVisible.value = false
    await load()
  } catch (err) {
    showError(err, '更新失败')
  } finally {
    savingEdit.value = false
  }
}

async function removeCourse(course: Course): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除「${course.name}」前会检查班级、知识点、题目与试卷引用；存在引用时会被拒绝，不会级联清空。确认继续？`,
      '删除课程',
      { type: 'warning', confirmButtonText: '删除' },
    )
  } catch {
    return
  }
  try {
    await courseApi.remove(course.id)
    ElMessage.success('课程已删除')
    if (courses.value.length === 1 && page.value > 1) page.value -= 1
    await load()
  } catch (err) {
    showError(err, '删除失败')
  }
}

async function submitJoin(): Promise<void> {
  if (!joinCode.value.trim()) {
    ElMessage.warning('请输入六位邀请码')
    return
  }
  joining.value = true
  try {
    const cls = await classApi.join(joinCode.value.trim())
    ElMessage.success(`已加入「${cls?.name ?? '班级'}」`)
    joinVisible.value = false
    joinCode.value = ''
    await session.fetchMe()
    await load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加入失败')
  } finally {
    joining.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="课程与知识点" subtitle="课程是知识点、题库与班级的容器。学生只能看到自己所在班级的课程，教师可维护自己负责或授课的课程。">
      <template #actions>
        <el-button v-if="isStudent" @click="joinVisible = true">
          <el-icon><Plus /></el-icon>凭邀请码加入班级
        </el-button>
        <el-button v-if="canManage" type="primary" @click="createVisible = true">
          <el-icon><Plus /></el-icon>新建课程
        </el-button>
      </template>
    </PageHeader>

    <div class="course-toolbar">
      <el-input
        v-model="keyword"
        placeholder="搜索课程名称或编码"
        clearable
        class="course-toolbar__search"
        @keyup.enter="search"
        @clear="search"
      >
        <template #prefix><el-icon><Search /></el-icon></template>
      </el-input>
      <el-button @click="search">搜索</el-button>
      <span class="kt-muted course-toolbar__count">共 {{ total }} 门课程</span>
    </div>

    <AsyncState :loading="loading" :error="error" :empty="!courses.length && !loading" empty-text="没有匹配的课程" @retry="load">
      <div class="kt-grid kt-grid--3">
        <article v-for="course in courses" :key="course.id" class="course-card kt-card">
          <div class="course-card__head">
            <span class="course-card__code kt-mono">{{ course.code }}</span>
            <el-tag size="small" effect="plain">{{ course.semester }}</el-tag>
          </div>
          <h3 class="course-card__name">{{ course.name }}</h3>
          <p class="course-card__owner">负责人：{{ course.owner_name }}</p>
          <p class="course-card__hint kt-muted">知识点、题目与班级统计在课程详情中查看。</p>

          <div class="course-card__foot">
            <div class="course-card__actions">
              <el-button
                v-if="canManage"
                text
                type="primary"
                @click="router.push(`/teach/knowledge/${course.id}`)"
              >
                维护知识点
              </el-button>
              <el-button v-if="canEditCourse(course)" text @click="openEdit(course)">编辑</el-button>
              <el-button v-if="canEditCourse(course)" text type="danger" @click="removeCourse(course)">
                删除
              </el-button>
            </div>
            <el-button type="primary" link @click="router.push(`/courses/${course.id}`)">
              进入课程
            </el-button>
          </div>
        </article>
      </div>
    </AsyncState>

    <div v-if="total > pageSize" class="course-pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="pageSize"
        :total="total"
        layout="prev, pager, next"
        @current-change="load"
      />
    </div>

    <el-dialog v-model="createVisible" title="新建课程" width="440px">
      <el-form ref="createRef" :model="createForm" :rules="createRules" label-width="80px">
        <el-form-item label="课程编码" prop="code">
          <el-input v-model="createForm.code" placeholder="MATH-2026" />
        </el-form-item>
        <el-form-item label="课程名称" prop="name">
          <el-input v-model="createForm.name" placeholder="初中数学" />
        </el-form-item>
        <el-form-item label="学期" prop="semester">
          <el-input v-model="createForm.semester" placeholder="2026-fall" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editVisible" title="编辑课程" width="440px">
      <el-form ref="editRef" :model="editForm" :rules="editRules" label-width="80px">
        <el-form-item label="课程编码">
          <el-input :model-value="editingCode" disabled />
        </el-form-item>
        <el-form-item label="课程名称" prop="name">
          <el-input v-model="editForm.name" />
        </el-form-item>
        <el-form-item label="学期" prop="semester">
          <el-input v-model="editForm.semester" />
        </el-form-item>
      </el-form>
      <p class="kt-muted edit-hint">课程编码创建后不可修改；负责人不随编辑变化。</p>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingEdit" @click="submitEdit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="joinVisible" title="加入班级" width="420px">
      <p class="kt-secondary join-hint">向任课教师索取六位邀请码，例如演示班级的 <span class="kt-mono">KT2026</span>。</p>
      <el-input v-model="joinCode" maxlength="6" placeholder="六位邀请码" size="large" class="kt-mono" @keyup.enter="submitJoin" />
      <template #footer>
        <el-button @click="joinVisible = false">取消</el-button>
        <el-button type="primary" :loading="joining" @click="submitJoin">加入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.course-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}

.course-toolbar__search {
  max-width: 320px;
}

.course-toolbar__count {
  margin-left: auto;
  font-size: 12.5px;
}

.course-card {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  transition: all 0.2s ease;
}

.course-card:hover {
  box-shadow: var(--kt-shadow);
  transform: translateY(-2px);
}

.course-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.course-card__code {
  font-size: 11.5px;
  letter-spacing: 0.5px;
  color: var(--kt-primary);
  background: #eef3ff;
  padding: 3px 8px;
  border-radius: 6px;
}

.course-card__name {
  margin-top: 12px;
  font-size: 17px;
}

.course-card__owner {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: var(--kt-text-muted);
}

.course-card__hint {
  margin: 10px 0 16px;
  font-size: 11.5px;
  line-height: 1.6;
}

.course-card__foot {
  margin-top: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}

.course-card__actions {
  display: flex;
  gap: 2px;
}

.course-pager {
  display: flex;
  justify-content: center;
  margin-top: 20px;
}

.join-hint,
.edit-hint {
  margin: 0 0 12px;
  font-size: 12.5px;
  line-height: 1.7;
}
</style>
