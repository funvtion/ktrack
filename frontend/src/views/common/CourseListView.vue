<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { classApi, courseApi, type Course } from '@/api'
import { useSessionStore } from '@/stores/session'
import { formatDate } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const session = useSessionStore()
const router = useRouter()

const loading = ref(true)
const error = ref('')
const keyword = ref('')
const page = ref(1)
const size = ref(6)
const total = ref(0)
const courses = ref<Course[]>([])

const canManage = computed(() => session.hasRole('teacher', 'admin'))
const isStudent = computed(() => session.hasRole('student'))

const createVisible = ref(false)
const createRef = ref<FormInstance>()
const creating = ref(false)
const createForm = reactive({ code: '', name: '', semester: '2026-fall' })
const createRules: FormRules = {
  code: [{ required: true, message: '请输入课程编码', trigger: 'blur' }],
  name: [{ required: true, message: '请输入课程名称', trigger: 'blur' }],
  semester: [{ required: true, message: '请输入学期', trigger: 'blur' }],
}

const joinVisible = ref(false)
const joinCode = ref('')
const joining = ref(false)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await courseApi.list({ page: page.value, size: size.value, keyword: keyword.value })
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
    ElMessage.error(err instanceof Error ? err.message : '创建失败')
  } finally {
    creating.value = false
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
    <PageHeader title="课程与知识点" subtitle="课程是知识点、题库与班级的容器。学生只能看到自己所在班级的课程，教师可维护自己创建的课程。">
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
          <p class="course-card__owner">授课教师：{{ course.owner_name }}</p>

          <div class="course-card__stats">
            <div><strong>{{ course.knowledge_count }}</strong><span>知识点</span></div>
            <div><strong>{{ course.question_count }}</strong><span>题目</span></div>
            <div><strong>{{ course.class_count }}</strong><span>班级</span></div>
          </div>

          <div class="course-card__foot">
            <span class="kt-muted">{{ formatDate(course.created_at) }} 创建</span>
            <div class="course-card__actions">
              <el-button
                v-if="canManage"
                text
                type="primary"
                @click="router.push(`/teach/knowledge/${course.id}`)"
              >
                维护知识点
              </el-button>
              <el-button type="primary" link @click="router.push(`/courses/${course.id}`)">
                进入课程
              </el-button>
            </div>
          </div>
        </article>
      </div>
    </AsyncState>

    <div v-if="total > size" class="course-pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="size"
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

.course-card__stats {
  display: flex;
  gap: 18px;
  margin: 16px 0;
  padding: 12px 0;
  border-top: 1px dashed var(--kt-border);
  border-bottom: 1px dashed var(--kt-border);
}

.course-card__stats div {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.course-card__stats strong {
  font-size: 18px;
  color: var(--kt-text);
}

.course-card__stats span {
  font-size: 11.5px;
  color: var(--kt-text-muted);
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

.join-hint {
  margin: 0 0 12px;
  font-size: 12.5px;
  line-height: 1.7;
}
</style>
