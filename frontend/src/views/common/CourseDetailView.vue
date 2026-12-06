<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { courseApi, isMockMode, questionApi, type CourseDetail, type KnowledgeNode, type TestPaper } from '@/api'
import { useSessionStore } from '@/stores/session'
import { formatDate, percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import PageHeader from '@/components/PageHeader.vue'

const route = useRoute()
const router = useRouter()
const session = useSessionStore()

const courseId = computed(() => String(route.params.id))
const course = ref<CourseDetail | null>(null)
const tree = ref<KnowledgeNode[]>([])
const papers = ref<TestPaper[]>([])
const selected = ref<KnowledgeNode | null>(null)
const papersUnavailable = ref(false)
const papersLoading = ref(false)

const loading = ref(true)
const error = ref('')

const isStudent = computed(() => session.hasRole('student'))
const canManage = computed(() => session.hasRole('teacher', 'admin'))
const publishedPapers = computed(() => papers.value.filter((paper) => paper.status === 'published'))

function onSelect(node: unknown): void {
  selected.value = node as KnowledgeNode
}

async function loadPapers(): Promise<void> {
  papersLoading.value = true
  papersUnavailable.value = false
  try {
    papers.value = await questionApi.papers(courseId.value)
  } catch {
    papers.value = []
    papersUnavailable.value = true
  } finally {
    papersLoading.value = false
  }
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
    selected.value = treeData.nodes[0] ?? null
  } catch (err) {
    error.value = err instanceof Error ? err.message : '课程加载失败'
  } finally {
    loading.value = false
  }
  if (isMockMode) void loadPapers()
}

function startPractice(paperId: string): void {
  void router.push(`/practice/${paperId}`)
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader
      :title="course?.name ?? '课程详情'"
      :subtitle="course ? `${course.code} · ${course.semester} · 授课教师 ${course.owner_name}` : ''"
      back
    >
      <template #actions>
        <template v-if="canManage">
          <el-button @click="router.push(`/teach/knowledge/${courseId}`)">维护知识点</el-button>
          <el-button @click="router.push(`/teach/questions?course_id=${courseId}`)">题库</el-button>
          <el-button type="primary" @click="router.push('/teach/papers')">组卷</el-button>
        </template>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <div class="detail-grid">
        <section class="kt-card kt-card--pad">
          <div class="kt-section-title">知识点树</div>
          <p v-if="isStudent" class="detail-hint">
            点击知识点查看说明；标签颜色对应掌握度分档，灰色表示还没有作答记录。
          </p>
          <el-empty v-if="!tree.length" description="本课程还没有知识点" :image-size="70" />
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
              <div class="kp-node">
                <span class="kp-node__name">{{ data.name }}</span>
                <span class="kp-node__code kt-mono">{{ data.code }}</span>
                <MasteryTag v-if="isStudent" :value="data.mastery" />
              </div>
            </template>
          </el-tree>

          <el-divider v-if="selected" />
          <div v-if="selected" class="kp-detail">
            <div class="kp-detail__head">
              <h4>{{ selected.name }}</h4>
              <el-tag v-if="isStudent" size="small" effect="plain">
                掌握度 {{ percent(selected.mastery) }}
              </el-tag>
            </div>
            <p class="kp-detail__desc">{{ selected.description || '暂无说明' }}</p>
            <div v-if="isStudent" class="kp-detail__actions">
              <el-button size="small" @click="router.push(`/wrong-book?knowledge_id=${selected.id}`)">
                该知识点的错题
              </el-button>
              <el-button size="small" @click="router.push({ name: 'recommend' })">查看推荐练习</el-button>
            </div>
          </div>
        </section>

        <section class="detail-side">
          <div class="kt-card kt-card--pad">
            <div class="kt-section-title">课程概况</div>
            <div class="overview">
              <div><span>知识点</span><strong>{{ course?.knowledge_point_count ?? 0 }}</strong></div>
              <div><span>题目</span><strong>{{ course?.question_count ?? 0 }}</strong></div>
              <div><span>班级</span><strong>{{ course?.class_count ?? 0 }}</strong></div>
            </div>
            <p class="kt-muted overview__meta">{{ formatDate(course?.created_at) }} 创建</p>
          </div>

          <div v-if="isStudent && !isMockMode" class="kt-card kt-card--pad">
            <div class="kt-section-title">练习试卷</div>
            <p class="detail-hint">查看老师发布给你所在班级的试卷，开始作答或查看已提交试卷的成绩。</p>
            <el-button type="primary" @click="router.push({ name: 'student-publications', query: { course_id: courseId } })">
              查看本课程试卷
            </el-button>
          </div>
          <div v-else-if="isMockMode" class="kt-card kt-card--pad">
            <div class="kt-section-title">练习试卷</div>
            <el-alert
              v-if="papersUnavailable"
              type="info"
              :closable="false"
              show-icon
              title="练习试卷加载失败"
              description="请刷新页面后重试。"
            />
            <el-skeleton v-else-if="papersLoading" :rows="3" animated />
            <el-empty v-else-if="!publishedPapers.length" description="暂无已发布试卷" :image-size="70" />
            <div v-else class="paper-list">
              <div v-for="paper in publishedPapers" :key="paper.id" class="paper-item">
                <div class="paper-item__main">
                  <strong>{{ paper.title }}</strong>
                  <span class="kt-muted">{{ paper.question_count }} 题 · {{ paper.total_score }} 分</span>
                </div>
                <el-button v-if="isStudent" type="primary" size="small" @click="startPractice(paper.id)">
                  开始作答
                </el-button>
                <el-tag v-else size="small" type="success">已发布</el-tag>
              </div>
            </div>
            <p v-if="isStudent && !papersUnavailable" class="kt-muted paper-hint">
              提交后立即判分，并按知识点更新掌握度、生成错题。
            </p>
          </div>
        </section>
      </div>
    </AsyncState>
  </div>
</template>

<style scoped>
.detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(320px, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1050px) {
  .detail-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.detail-hint {
  margin: -4px 0 12px;
  font-size: 12px;
  color: var(--kt-text-muted);
  line-height: 1.6;
}

.kp-node {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding-right: 8px;
}

.kp-node__name {
  font-size: 13.5px;
}

.kp-node__code {
  font-size: 11px;
  color: var(--kt-text-muted);
  background: #f2f5fa;
  border-radius: 5px;
  padding: 1px 6px;
}

.kp-node :deep(.mastery),
.kp-node .mastery {
  margin-left: auto;
}

.kp-detail__head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.kp-detail__head h4 {
  font-size: 15px;
}

.kp-detail__desc {
  margin: 8px 0 12px;
  font-size: 13px;
  line-height: 1.8;
  color: var(--kt-text-secondary);
}

.kp-detail__actions {
  display: flex;
  gap: 8px;
}

.detail-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.overview {
  display: flex;
  gap: 14px;
}

.overview div {
  flex: 1;
  padding: 10px 12px;
  border-radius: 9px;
  background: #f7f9fd;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.overview span {
  font-size: 11.5px;
  color: var(--kt-text-muted);
}

.overview strong {
  font-size: 19px;
}

.overview__meta {
  margin: 12px 0 0;
  font-size: 11.5px;
}

.paper-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.paper-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 13px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  background: #fbfcfe;
}

.paper-item__main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.paper-item__main strong {
  font-size: 13px;
}

.paper-item__main span {
  font-size: 11.5px;
}

.paper-hint {
  margin: 12px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
}
</style>
