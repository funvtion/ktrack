<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { EChartsOption } from 'echarts'
import {
  attemptApi,
  classApi,
  isMockMode,
  learningApi,
  publicationApi,
  questionApi,
  adminApi,
  type AttemptHistoryItem,
  type ClassGroup,
  type LearningCurve,
  type PublicationSummary,
  type RecommendItem,
  type WrongQuestion,
} from '@/api'
import type { AdminBasicStats as AdminStats, AdminAuditLog as AuditLog } from '@/api/adminTypes'
import { useSessionStore } from '@/stores/session'
import { formatDateTime, percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import CauseTag from '@/components/CauseTag.vue'
import EChart from '@/components/EChart.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import StatCard from '@/components/StatCard.vue'

const session = useSessionStore()
const router = useRouter()

const loading = ref(true)
const error = ref('')

const history = ref<AttemptHistoryItem[]>([])
const wrongs = ref<WrongQuestion[]>([])
const recommend = ref<RecommendItem[]>([])
const curve = ref<LearningCurve | null>(null)

const classes = ref<ClassGroup[]>([])
const questionTotal = ref(0)
const recentPublicationLimit = 6
const publications = ref<Pick<PublicationSummary, 'id' | 'title' | 'question_count' | 'published_at'>[]>([])
const publicationTotal = ref<number | null>(null)
const publicationsLoading = ref(false)
const publicationsError = ref('')

const stats = ref<AdminStats | null>(null)
const logs = ref<AuditLog[]>([])

const isStudent = computed(() => session.primaryRole === 'student')
const isTeacher = computed(() => session.primaryRole === 'teacher')

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 6) return '夜深了'
  if (hour < 12) return '早上好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

const roleTitle = computed(() => {
  if (isStudent.value) return '今天先把最薄弱的知识点补上'
  if (isTeacher.value) return '题库、组卷与班级学情都在这条线上'
  return '系统健康、权限与参数变更一眼可见'
})

const avgMastery = computed(() => {
  const points = curve.value?.overall ?? []
  return points.length ? points[points.length - 1].mastery : null
})

const openWrongs = computed(() => wrongs.value.filter((row) => row.status === 'open').length)
const passRate = computed(() => {
  if (!history.value.length) return 0
  const passed = history.value.filter((row) => row.accuracy >= 0.6).length
  return passed / history.value.length
})

const curveOption = computed<EChartsOption>(() => {
  const points = curve.value?.overall ?? []
  return {
    title: {
      text: '平均掌握度趋势（近 30 天）',
      left: 0,
      textStyle: { fontSize: 13, fontWeight: 600, color: '#56637a' },
    },
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value) => `${(Number(value) * 100).toFixed(0)}%`,
    },
    grid: { left: 48, right: 18, top: 46, bottom: 30 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: points.map((point) => point.date.slice(5)),
      axisLine: { lineStyle: { color: '#e3e8f0' } },
      axisLabel: { color: '#8a94a6', fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 1,
      name: '掌握度',
      nameTextStyle: { color: '#8a94a6', fontSize: 11 },
      axisLabel: { color: '#8a94a6', fontSize: 11, formatter: (value: number) => `${Math.round(value * 100)}%` },
      splitLine: { lineStyle: { color: '#eef1f7' } },
    },
    series: [
      {
        name: '平均掌握度',
        type: 'line',
        smooth: true,
        symbol: 'circle',
        symbolSize: 6,
        data: points.map((point) => point.mastery),
        lineStyle: { color: '#2f6bff', width: 2.4 },
        itemStyle: { color: '#2f6bff' },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: 'rgba(47,107,255,0.28)' },
              { offset: 1, color: 'rgba(47,107,255,0.02)' },
            ],
          },
        },
      },
    ],
  }
})

async function loadPublications(): Promise<void> {
  publicationsLoading.value = true
  publicationsError.value = ''
  publicationTotal.value = null
  try {
    if (isMockMode) {
      const published = (await questionApi.papers())
        .filter((paper) => paper.status === 'published')
        .map((paper) => ({ ...paper, published_at: paper.created_at }))
      publicationTotal.value = published.length
      publications.value = published
    } else {
      const courseIds = [...new Set(classes.value.map((group) => group.course_id))]
      const pages = await Promise.all(courseIds.map((course_id) =>
        publicationApi.list({ course_id, page: 1, page_size: recentPublicationLimit }),
      ))
      publicationTotal.value = pages.reduce((total, page) => total + page.total, 0)
      publications.value = pages.flatMap((page) => page.items)
    }
    publications.value = publications.value
      .sort((left, right) => Date.parse(right.published_at) - Date.parse(left.published_at))
      .slice(0, recentPublicationLimit)
  } catch (err) {
    publicationsError.value = err instanceof Error ? err.message : '试卷列表加载失败'
  } finally {
    publicationsLoading.value = false
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const userId = session.user?.id ?? ''
    if (isStudent.value) {
      const [historyPage, wrongPage, recommendList, curveData] = await Promise.all([
        attemptApi.history(userId, 1, 5),
        learningApi.wrongQuestions({ page: 1, size: 5 }),
        learningApi.recommend(3),
        learningApi.learningCurve(userId),
      ])
      history.value = historyPage.items
      wrongs.value = wrongPage.items
      recommend.value = recommendList
      curve.value = curveData
    } else if (isTeacher.value) {
      const [classList, questionPage] = await Promise.all([
        classApi.list(),
        questionApi.list({ page: 1, page_size: 1 }),
      ])
      classes.value = classList
      questionTotal.value = questionPage.total
      void loadPublications()
    } else {
      const [statsData, logPage] = await Promise.all([
        adminApi.stats(),
        adminApi.auditLogs({ page: 1, size: 6 }),
      ])
      stats.value = statsData
      logs.value = logPage.items
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '工作台数据加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <section class="hero">
      <div class="hero__text">
        <p class="hero__greeting">{{ greeting }}，{{ session.displayName }}</p>
        <h1>{{ roleTitle }}</h1>
        <p class="hero__desc">
          <template v-if="isStudent">
            每次提交作答都会触发 BKT 更新，掌握度写进快照，错题自动归档。
            先看推荐、再做题，闭环才算跑通。
          </template>
          <template v-else-if="isTeacher">
            题库与组卷决定学生看到什么，班级学情决定下一步补哪里。
            试卷发布前请检查难度分布是否可行。
          </template>
          <template v-else>
            查看平台基础统计、管理用户角色并查询已有审计记录。
            课程追踪参数与其他业务管理随对应模块接入。
          </template>
        </p>
        <div class="hero__actions">
          <template v-if="isStudent">
            <el-button type="primary" @click="router.push('/recommend')">领取推荐练习</el-button>
            <el-button @click="router.push('/wrong-book')">打开错题本</el-button>
          </template>
          <template v-else-if="isTeacher">
            <el-button type="primary" @click="router.push('/teach/papers')">去组卷</el-button>
            <el-button @click="router.push('/teach/analytics')">看班级学情</el-button>
          </template>
          <template v-else>
            <el-button type="primary" @click="router.push('/admin/users')">管理用户角色</el-button>
            <el-button @click="router.push('/admin/audit')">查看审计日志</el-button>
          </template>
        </div>
      </div>
      <div class="hero__badge">
        <span class="hero__badge-label">当前角色</span>
        <span class="hero__badge-value">{{ isStudent ? '学生' : isTeacher ? '教师' : '管理员' }}</span>
        <span class="hero__badge-date">{{ new Date().toLocaleDateString('zh-CN') }}</span>
      </div>
    </section>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <!-- ---------------- 学生 ---------------- -->
      <template v-if="isStudent">
        <div class="kt-grid kt-grid--4 dashboard__stats">
          <StatCard label="平均掌握度" :value="percent(avgMastery)" tone="primary" hint="全部知识点均值" />
          <StatCard label="待订正错题" :value="openWrongs" unit="道" tone="danger" hint="错题本中未订正" />
          <StatCard label="累计作答" :value="history.length" unit="次" tone="success" hint="最近 5 次已列出" />
          <StatCard label="及格率" :value="percent(passRate)" tone="warning" hint="正确率 ≥ 60% 视为及格" />
        </div>

        <div class="kt-grid dashboard__main">
          <section class="kt-card kt-card--pad">
            <EChart :option="curveOption" :empty="!(curve?.overall.length)" empty-text="还没有作答记录" height="286px" />
          </section>

          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">最近作答</div>
            <el-table :data="history" size="small" :show-header="true">
              <el-table-column prop="test_title" label="试卷" min-width="150" show-overflow-tooltip />
              <el-table-column label="得分" width="86">
                <template #default="{ row }">{{ row.score }}/{{ row.total_score }}</template>
              </el-table-column>
              <el-table-column label="正确率" width="86">
                <template #default="{ row }">{{ percent(row.accuracy) }}</template>
              </el-table-column>
              <el-table-column label="时间" width="130">
                <template #default="{ row }">{{ formatDateTime(row.submitted_at) }}</template>
              </el-table-column>
            </el-table>
          </section>
        </div>

        <div class="kt-grid kt-grid--2 dashboard__bottom">
          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">待订正错题</div>
            <el-empty v-if="!wrongs.length" description="没有待订正的错题，保持住" :image-size="70" />
            <div v-else class="wrong-list">
              <div v-for="item in wrongs" :key="item.id" class="wrong-item">
                <div class="wrong-item__main">
                  <p class="wrong-item__stem kt-ellipsis">{{ item.question.stem }}</p>
                  <div class="wrong-item__meta">
                    <span>{{ item.knowledge_name }}</span>
                    <CauseTag :cause="item.cause" />
                  </div>
                </div>
                <MasteryTag :value="item.mastery" />
              </div>
            </div>
          </section>

          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">为你推荐</div>
            <el-empty v-if="!recommend.length" description="暂无可推荐题目" :image-size="70" />
            <div v-else class="recommend-list">
              <div v-for="item in recommend" :key="item.question.id" class="recommend-item">
                <div class="recommend-item__head">
                  <el-tag size="small" type="warning" effect="plain">{{ item.knowledge_name }}</el-tag>
                  <MasteryTag :value="item.mastery" />
                </div>
                <p class="recommend-item__stem">{{ item.question.stem }}</p>
                <p class="recommend-item__reason">{{ item.reason }}</p>
              </div>
            </div>
          </section>
        </div>
      </template>

      <!-- ---------------- 教师 ---------------- -->
      <template v-else-if="isTeacher">
        <div class="kt-grid kt-grid--4 dashboard__stats">
          <StatCard label="我的班级" :value="classes.length" unit="个" tone="primary" hint="含全部课程" />
          <StatCard
            label="班级学生"
            :value="classes.reduce((sum, cls) => sum + cls.member_count, 0)"
            unit="人"
            tone="success"
          />
          <StatCard label="题库总量" :value="questionTotal" unit="道" tone="warning" hint="含草稿与停用" />
          <StatCard label="已发布试卷" :value="publicationTotal ?? '—'" :unit="publicationTotal === null ? '' : '份'" tone="info" />
        </div>

        <div class="kt-grid dashboard__main">
          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">我的班级</div>
            <el-table :data="classes" size="small">
              <el-table-column prop="name" label="班级" min-width="120" />
              <el-table-column prop="course_name" label="课程" min-width="150" show-overflow-tooltip />
              <el-table-column label="人数" width="80">
                <template #default="{ row }">{{ row.member_count }}</template>
              </el-table-column>
              <el-table-column label="操作" width="100">
                <template #default="{ row }">
                  <el-button text type="primary" @click="router.push(`/teach/analytics?class_id=${row.id}`)">
                    学情
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </section>

          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">最近发布</div>
            <AsyncState
              :loading="publicationsLoading"
              :error="publicationsError"
              :empty="publications.length === 0"
              empty-text="暂无已发布试卷"
              @retry="loadPublications"
            >
              <el-table :data="publications" size="small">
                <el-table-column prop="title" label="试卷" min-width="160" show-overflow-tooltip />
                <el-table-column prop="question_count" label="题量" width="70" />
                <el-table-column label="发布时间" width="130">
                  <template #default="{ row }">{{ formatDateTime(row.published_at) }}</template>
                </el-table-column>
              </el-table>
            </AsyncState>
          </section>
        </div>

        <section class="kt-card kt-card--pad dashboard__bottom">
          <div class="kt-section-title">每周固定动作</div>
          <div class="kt-grid kt-grid--3">
            <div class="action-card" @click="router.push('/courses')">
              <el-icon><Collection /></el-icon>
              <div>
                <strong>维护课程与知识点</strong>
                <p>新增知识点、维护前驱关系，系统会拒绝成环。</p>
              </div>
            </div>
            <div class="action-card" @click="router.push('/teach/questions')">
              <el-icon><EditPen /></el-icon>
              <div>
                <strong>整理题库</strong>
                <p>四种题型 + CSV 批量导入，导入报告逐行定位错误。</p>
              </div>
            </div>
            <div class="action-card" @click="router.push('/teach/analytics')">
              <el-icon><DataAnalysis /></el-icon>
              <div>
                <strong>查看班级学情</strong>
                <p>知识点 × 学生掌握度表，薄弱点可下钻到个人。</p>
              </div>
            </div>
          </div>
        </section>
      </template>

      <!-- ---------------- 管理员 ---------------- -->
      <template v-else>
        <div class="kt-grid kt-grid--4 dashboard__stats">
          <StatCard label="用户总数" :value="stats?.user_count ?? 0" unit="人" tone="primary" :hint="`学生 ${stats?.student_count ?? 0} · 教师 ${stats?.teacher_count ?? 0}`" />
          <StatCard label="课程 / 题目" :value="`${stats?.course_count ?? 0} / ${stats?.question_count ?? 0}`" tone="success" />
          <StatCard label="作答总量" :value="stats?.attempt_count ?? '暂未接入'" tone="warning" />
          <StatCard label="全局平均掌握度" :value="stats?.avg_mastery == null ? '无数据' : percent(stats.avg_mastery)" tone="danger" />
        </div>

        <div class="kt-grid dashboard__main">
          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">最近审计日志</div>
            <el-timeline>
              <el-timeline-item
                v-for="log in logs"
                :key="log.id"
                :timestamp="formatDateTime(log.created_at)"
                :type="log.result === 'success' ? 'success' : log.result === 'failure' ? 'danger' : 'info'"
              >
                <div class="log-line">
                  <strong>{{ log.action }}</strong>
                  <span class="kt-muted">{{ log.actor_name }}</span>
                </div>
                <p class="log-detail">{{ log.detail }}</p>
              </el-timeline-item>
            </el-timeline>
          </section>

          <section class="kt-card kt-card--pad">
            <div class="kt-section-title">快速入口</div>
            <div class="action-stack">
              <div class="action-card" @click="router.push('/admin/users')">
                <el-icon><User /></el-icon>
                <div><strong>用户与角色</strong><p>调整角色立即改变可访问范围。</p></div>
              </div>
              <div class="action-card" @click="router.push('/admin/params')">
                <el-icon><Setting /></el-icon>
                <div><strong>系统参数</strong><p>掌握度阈值与 BKT 五参数。</p></div>
              </div>
              <div class="action-card" @click="router.push('/admin/audit')">
                <el-icon><Tickets /></el-icon>
                <div><strong>审计日志</strong><p>按操作者、动作、时间筛选。</p></div>
              </div>
            </div>
          </section>
        </div>
      </template>
    </AsyncState>
  </div>
</template>

<style scoped>
.hero {
  display: flex;
  gap: 20px;
  align-items: center;
  padding: 26px 28px;
  margin-bottom: 18px;
  border-radius: 16px;
  color: #fff;
  background:
    radial-gradient(700px 260px at 12% 0%, rgba(20, 184, 166, 0.32), transparent 60%),
    linear-gradient(120deg, #12294f 0%, #1c3f7d 100%);
  box-shadow: var(--kt-shadow);
}

.hero__text {
  flex: 1;
  min-width: 0;
}

.hero__greeting {
  margin: 0;
  font-size: 12.5px;
  color: #a9c0e4;
  letter-spacing: 0.4px;
}

.hero h1 {
  margin-top: 6px;
  font-size: 22px;
  color: #fff;
}

.hero__desc {
  margin: 8px 0 0;
  max-width: 640px;
  font-size: 13px;
  line-height: 1.75;
  color: #c3d4ec;
}

.hero__actions {
  margin-top: 16px;
  display: flex;
  gap: 10px;
}

.hero__badge {
  width: 148px;
  flex-shrink: 0;
  padding: 16px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.1);
  border: 1px solid rgba(255, 255, 255, 0.14);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.hero__badge-label {
  font-size: 11px;
  color: #a9c0e4;
}

.hero__badge-value {
  font-size: 20px;
  font-weight: 700;
}

.hero__badge-date {
  margin-top: 8px;
  font-size: 11.5px;
  color: #a9c0e4;
}

.dashboard__stats {
  margin-bottom: 16px;
}

.dashboard__main {
  grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr);
  margin-bottom: 16px;
  align-items: start;
}

.dashboard__bottom {
  margin-bottom: 24px;
}

@media (max-width: 1100px) {
  .dashboard__main {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 760px) {
  .hero {
    flex-direction: column;
    align-items: flex-start;
  }
  .hero__badge {
    width: 100%;
  }
}

.wrong-list,
.recommend-list,
.action-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.wrong-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  background: #fbfcfe;
}

.wrong-item__main {
  flex: 1;
  min-width: 0;
}

.wrong-item__stem {
  margin: 0;
  font-size: 13px;
}

.wrong-item__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  font-size: 11.5px;
  color: var(--kt-text-muted);
}

.recommend-item {
  padding: 12px 14px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  background: linear-gradient(180deg, #f8fbff, #fff);
}

.recommend-item__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.recommend-item__stem {
  margin: 8px 0 0;
  font-size: 13px;
  font-weight: 500;
}

.recommend-item__reason {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--kt-text-muted);
}

.action-card {
  display: flex;
  gap: 12px;
  align-items: flex-start;
  padding: 14px 16px;
  border: 1px solid var(--kt-border);
  border-radius: 11px;
  background: #fbfcfe;
  cursor: pointer;
  transition: all 0.18s ease;
}

.action-card:hover {
  border-color: var(--kt-primary);
  box-shadow: var(--kt-shadow-sm);
  transform: translateY(-1px);
}

.action-card .el-icon {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: 9px;
  display: grid;
  place-items: center;
  font-size: 17px;
  color: var(--kt-primary);
  background: #eef3ff;
}

.action-card strong {
  font-size: 13.5px;
}

.action-card p {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--kt-text-muted);
}

.log-line {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
}

.log-detail {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--kt-text-muted);
}
</style>
