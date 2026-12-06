import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import type { Role } from '@/api'
import { setSessionExpiredHandler, useSessionStore } from '@/stores/session'
import AppShell from '@/layouts/AppShell.vue'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    roles?: Role[]
    title?: string
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/auth/LoginView.vue'),
    meta: { public: true, title: '登录' },
  },
  {
    path: '/register',
    name: 'register',
    component: () => import('@/views/auth/RegisterView.vue'),
    meta: { public: true, title: '注册' },
  },
  {
    // W0 联调靶子页的正式版：公开路由，不依赖登录，方便任意环境验证 engine 与 nginx 转发
    path: '/replay',
    name: 'replay',
    component: () => import('@/views/ReplayView.vue'),
    meta: { public: true, title: '序列重放' },
  },
  {
    path: '/',
    component: AppShell,
    children: [
      { path: '', redirect: '/dashboard' },
      {
        path: 'dashboard',
        name: 'dashboard',
        component: () => import('@/views/DashboardView.vue'),
        meta: { title: '工作台' },
      },
      {
        path: 'profile',
        name: 'profile',
        component: () => import('@/views/ProfileView.vue'),
        meta: { title: '个人资料' },
      },
      {
        path: 'courses',
        name: 'courses',
        component: () => import('@/views/common/CourseListView.vue'),
        meta: { title: '课程' },
      },
      {
        path: 'courses/:id',
        name: 'course-detail',
        component: () => import('@/views/common/CourseDetailView.vue'),
        meta: { title: '课程详情' },
      },
      // ---------------- 学生 ----------------
      {
        path: 'class-timetable',
        name: 'class-timetable',
        component: () => import('@/views/common/TimetableView.vue'),
        meta: { title: '班级课表', roles: ['student', 'teacher'] },
      },
      {
        path: 'student/assistant',
        name: 'student-assistant',
        component: () => import('@/views/common/StudyAssistantView.vue'),
        meta: { title: '学习助手', roles: ['student'] },
      },
      {
        path: 'practice/:testId',
        name: 'practice',
        component: () => import('@/views/student/PracticeView.vue'),
        meta: { title: '在线作答', roles: ['student'] },
      },
      {
        path: 'attempts/:id/result',
        name: 'attempt-result',
        component: () => import('@/views/student/AttemptResultView.vue'),
        meta: { title: '判分结果', roles: ['student'] },
      },
      {
        path: 'history',
        name: 'history',
        component: () => import('@/views/student/HistoryView.vue'),
        meta: { title: '作答历史', roles: ['student'] },
      },
      {
        path: 'wrong-book',
        name: 'wrong-book',
        component: () => import('@/views/student/WrongBookView.vue'),
        meta: { title: '错题本', roles: ['student'] },
      },
      {
        path: 'recommend',
        name: 'recommend',
        component: () => import('@/views/student/RecommendView.vue'),
        meta: { title: '推荐练习', roles: ['student'] },
      },
      {
        path: 'my-analytics',
        name: 'my-analytics',
        component: () => import('@/views/student/MyAnalyticsView.vue'),
        meta: { title: '我的学情', roles: ['student'] },
      },
      {
        path: 'student/publications',
        name: 'student-publications',
        component: () => import('@/views/student/StudentPublicationView.vue'),
        meta: { title: '正式作答', roles: ['student'] },
      },
      {
        path: 'student/publications/:id/attempt',
        name: 'student-publication-attempt',
        component: () => import('@/views/student/OfficialPracticeView.vue'),
        meta: { title: '正式作答', roles: ['student'] },
      },
      {
        path: 'student/official-result/:id',
        name: 'student-official-result',
        component: () => import('@/views/student/OfficialResultView.vue'),
        meta: { title: '正式作答结果', roles: ['student'] },
      },
      {
        path: 'student/official-history',
        name: 'student-official-history',
        component: () => import('@/views/student/OfficialHistoryView.vue'),
        meta: { title: '正式作答历史', roles: ['student'] },
      },
      // ---------------- 教师 ----------------
      {
        path: 'teach/timetable',
        name: 'teacher-timetable',
        component: () => import('@/views/common/TimetableView.vue'),
        meta: { title: '教师课表', roles: ['teacher'] },
      },
      {
        path: 'teach/assistant',
        name: 'teacher-assistant',
        component: () => import('@/views/common/StudyAssistantView.vue'),
        meta: { title: '教学助手', roles: ['teacher'] },
      },
      {
        path: 'teach/classes',
        name: 'teach-classes',
        component: () => import('@/views/teacher/ClassManageView.vue'),
        meta: { title: '班级与邀请码', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/knowledge/:courseId',
        name: 'teach-knowledge',
        component: () => import('@/views/teacher/KnowledgeManageView.vue'),
        meta: { title: '知识点维护', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/questions',
        name: 'teach-questions',
        component: () => import('@/views/teacher/QuestionBankView.vue'),
        meta: { title: '题库管理', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/questions/new',
        name: 'question-new',
        component: () => import('@/views/teacher/QuestionEditorView.vue'),
        meta: { title: '新建题目', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/questions/:id/edit',
        name: 'question-edit',
        component: () => import('@/views/teacher/QuestionEditorView.vue'),
        meta: { title: '编辑题目', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/papers',
        name: 'teach-papers',
        component: () => import('@/views/teacher/TestDraftView.vue'),
        meta: { title: '组卷草稿与发布', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/publications',
        name: 'teach-publications',
        component: () => import('@/views/teacher/PublicationListView.vue'),
        meta: { title: '已发布试卷', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/question-requests',
        name: 'teach-question-requests',
        component: () => import('@/views/teacher/QuestionRequestView.vue'),
        meta: { title: '题目申请', roles: ['teacher'] },
      },
      {
        path: 'teach/tracing',
        name: 'teach-tracing',
        component: () => import('@/views/teacher/TracingConfigView.vue'),
        meta: { title: '追踪参数与重放', roles: ['teacher', 'admin'] },
      },
      {
        path: 'teach/analytics',
        name: 'teach-analytics',
        component: () => import('@/views/teacher/ClassAnalyticsView.vue'),
        meta: { title: '班级学情', roles: ['teacher', 'admin'] },
      },
      // ---------------- 管理员 ----------------
      {
        path: 'admin/timetable',
        name: 'admin-timetable',
        component: () => import('@/views/admin/TimetableManageView.vue'),
        meta: { title: '课表管理', roles: ['admin'] },
      },
      {
        path: 'admin/users',
        name: 'admin-users',
        component: () => import('@/views/admin/UserManageView.vue'),
        meta: { title: '用户与角色', roles: ['admin'] },
      },
      {
        path: 'admin/params',
        name: 'admin-params',
        component: () => import('@/views/admin/ParamConfigView.vue'),
        meta: { title: '系统参数', roles: ['admin'] },
      },
      {
        path: 'admin/stats',
        name: 'admin-stats',
        component: () => import('@/views/admin/StatsView.vue'),
        meta: { title: '数据看板', roles: ['admin'] },
      },
      {
        path: 'admin/audit',
        name: 'admin-audit',
        component: () => import('@/views/admin/AuditLogView.vue'),
        meta: { title: '审计日志', roles: ['admin'] },
      },
      {
        path: 'admin/question-reviews',
        name: 'admin-question-reviews',
        component: () => import('@/views/admin/QuestionReviewView.vue'),
        meta: { title: '题目审核', roles: ['admin'] },
      },
    ],
  },
  {
    path: '/403',
    name: 'forbidden',
    component: () => import('@/views/error/ForbiddenView.vue'),
    meta: { public: true, title: '无权限' },
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/error/NotFoundView.vue'),
    meta: { public: true, title: '页面不存在' },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

setSessionExpiredHandler(() => {
  const current = router.currentRoute.value
  if (current.name === 'login') return
  void router.replace({ name: 'login', query: { redirect: current.fullPath } })
})

router.beforeEach(async (to) => {
  const session = useSessionStore()

  if (to.meta.public) {
    if (to.name === 'login' && session.isAuthenticated && session.user) {
      return { name: 'dashboard' }
    }
    return true
  }

  if (!session.isAuthenticated) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  if (!session.user) {
    try {
      await session.fetchMe()
    } catch {
      session.clear()
      return { name: 'login', query: { redirect: to.fullPath } }
    }
  }

  const allowed = to.meta.roles
  if (allowed && allowed.length && !allowed.some((role) => session.roles.includes(role))) {
    return { name: 'forbidden' }
  }

  return true
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · KTrack` : 'KTrack · 知识追踪学习平台'
})

export default router
