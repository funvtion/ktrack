<script setup lang="ts">
import { computed, markRaw, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import {
  Clock,
  Collection,
  DataAnalysis,
  Document,
  EditPen,
  Histogram,
  Odometer,
  Reading,
  Setting,
  Tickets,
  TrendCharts,
  User,
  Warning,
} from '@element-plus/icons-vue'
import { isMockMode } from '@/api'
import { useSessionStore } from '@/stores/session'
import { roleLabel, roleTagType } from '@/utils/format'

interface MenuItem {
  path: string
  label: string
  icon: Component
  realData?: boolean
}

const session = useSessionStore()
const route = useRoute()
const router = useRouter()

const collapsed = ref(false)

const studentMenu: MenuItem[] = [
  { path: '/dashboard', label: '工作台', icon: markRaw(Odometer) },
  { path: '/class-timetable', label: '班级课表', icon: markRaw(Clock), realData: true },
  { path: '/courses', label: '课程与知识点', icon: markRaw(Collection) },
  { path: '/student/publications', label: '正式作答', icon: markRaw(Reading) },
  { path: '/student/official-history', label: '正式历史', icon: markRaw(Clock) },
  { path: '/my-analytics', label: '我的学情', icon: markRaw(TrendCharts) },
  { path: '/student/assistant', label: '学习助手', icon: markRaw(DataAnalysis), realData: true },
  { path: '/wrong-book', label: '错题本', icon: markRaw(Warning) },
  { path: '/recommend', label: '推荐练习', icon: markRaw(Reading) },
  { path: '/history', label: '作答历史', icon: markRaw(Clock) },
]

const teacherMenu: MenuItem[] = [
  { path: '/dashboard', label: '工作台', icon: markRaw(Odometer) },
  { path: '/teach/timetable', label: '教师课表', icon: markRaw(Clock), realData: true },
  { path: '/class-timetable', label: '班级课表', icon: markRaw(Collection), realData: true },
  { path: '/courses', label: '课程与知识点', icon: markRaw(Collection) },
  { path: '/teach/classes', label: '班级与邀请码', icon: markRaw(User) },
  { path: '/teach/questions', label: '题库管理', icon: markRaw(EditPen) },
  { path: '/teach/question-requests', label: '题目申请', icon: markRaw(Tickets) },
  { path: '/teach/papers', label: '组卷草稿', icon: markRaw(Document) },
  { path: '/teach/publications', label: '发布管理', icon: markRaw(Tickets) },
  { path: '/teach/tracing', label: '追踪参数', icon: markRaw(TrendCharts) },
  { path: '/teach/analytics', label: '班级学情', icon: markRaw(DataAnalysis) },
  { path: '/teach/assistant', label: '教学助手', icon: markRaw(DataAnalysis), realData: true },
]

const adminMenu: MenuItem[] = [
  { path: '/admin/stats', label: '数据看板', icon: markRaw(Histogram) },
  { path: '/admin/timetable', label: '课表管理', icon: markRaw(Clock), realData: true },
  { path: '/admin/users', label: '用户与角色', icon: markRaw(User) },
  { path: '/admin/question-reviews', label: '题目审核', icon: markRaw(EditPen) },
  { path: '/teach/papers', label: '组卷草稿', icon: markRaw(Document) },
  { path: '/teach/publications', label: '发布管理', icon: markRaw(Tickets) },
  { path: '/teach/tracing', label: '追踪重建', icon: markRaw(TrendCharts) },
  { path: '/admin/params', label: '系统参数', icon: markRaw(Setting) },
  { path: '/admin/audit', label: '审计日志', icon: markRaw(Tickets) },
  { path: '/courses', label: '课程与知识点', icon: markRaw(Collection) },
]

const menu = computed<MenuItem[]>(() => {
  const items = session.hasRole('admin') ? adminMenu : session.hasRole('teacher') ? teacherMenu : studentMenu
  return isMockMode ? items.filter(({ realData }) => !realData) : items
})

const activeMenu = computed(() => {
  const matched = menu.value
    .filter((item) => route.path === item.path || route.path.startsWith(`${item.path}/`))
    .sort((a, b) => b.path.length - a.path.length)[0]
  return matched?.path ?? route.path
})

const pageTitle = computed(() => (route.meta.title as string | undefined) ?? 'KTrack')

async function handleCommand(command: string): Promise<void> {
  if (command === 'profile') {
    await router.push('/profile')
    return
  }
  if (command === 'logout') {
    try {
      await ElMessageBox.confirm('退出后需要重新登录才能继续使用，确认退出？', '退出登录', {
        confirmButtonText: '退出',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
    await session.logout()
    await router.replace({ name: 'login' })
  }
}
</script>

<template>
  <div class="shell">
    <aside class="sidebar" :class="{ 'sidebar--collapsed': collapsed }">
      <div class="brand">
        <div class="brand__mark">KT</div>
        <div v-if="!collapsed" class="brand__text">
          <strong>KTrack</strong>
          <span>知识追踪学习平台</span>
        </div>
      </div>

      <el-scrollbar class="sidebar__scroll">
        <el-menu
          :default-active="activeMenu"
          :collapse="collapsed"
          :collapse-transition="false"
          router
          class="sidebar__menu"
          background-color="transparent"
          text-color="#b9c6dc"
          active-text-color="#ffffff"
        >
          <el-menu-item v-for="item in menu" :key="item.path" :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <template #title>{{ item.label }}</template>
          </el-menu-item>
        </el-menu>
      </el-scrollbar>

      <div v-if="!collapsed" class="sidebar__foot">
        <span class="sidebar__foot-line">SE-KTrack · 2026 秋</span>
        <span class="sidebar__foot-line sidebar__foot-line--dim">Vue 3 + FastAPI</span>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <el-button text class="topbar__toggle" @click="collapsed = !collapsed">
          <el-icon><component :is="collapsed ? 'Expand' : 'Fold'" /></el-icon>
        </el-button>

        <div class="topbar__title">
          <span class="topbar__page">{{ pageTitle }}</span>
          <el-tag v-if="isMockMode" size="small" type="warning" effect="plain" round>
            演示数据（本地 Mock）
          </el-tag>
        </div>

        <div class="topbar__right">
          <el-tag :type="roleTagType[session.primaryRole]" size="small" effect="light">
            {{ roleLabel[session.primaryRole] }}
          </el-tag>
          <el-dropdown trigger="click" @command="handleCommand">
            <span class="topbar__user">
              <el-avatar :size="28" class="topbar__avatar">{{ session.displayName.slice(0, 1) }}</el-avatar>
              <span class="topbar__name">{{ session.displayName }}</span>
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人资料</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="content">
        <router-view v-slot="{ Component }">
          <transition name="kt-fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  min-height: 100vh;
  background: var(--kt-bg);
}

.sidebar {
  width: 224px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: linear-gradient(180deg, #0f1f3d 0%, #16294e 100%);
  color: #fff;
  transition: width 0.2s ease;
}

.sidebar--collapsed {
  width: 64px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 18px 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.brand__mark {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: 9px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 13px;
  letter-spacing: 0.5px;
  color: #0f1f3d;
  background: linear-gradient(135deg, #7dd3fc, #14b8a6);
}

.brand__text {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
  overflow: hidden;
}

.brand__text strong {
  font-size: 15px;
  color: #fff;
}

.brand__text span {
  font-size: 11px;
  color: #8ea2c4;
  white-space: nowrap;
}

.sidebar__scroll {
  flex: 1;
  padding: 10px 8px;
}

.sidebar__menu {
  border-right: none;
}

.sidebar__menu :deep(.el-menu-item) {
  height: 44px;
  border-radius: 9px;
  margin-bottom: 4px;
  font-size: 13.5px;
}

.sidebar__menu :deep(.el-menu-item.is-active) {
  background: linear-gradient(90deg, rgba(47, 107, 255, 0.95), rgba(20, 184, 166, 0.75));
  font-weight: 600;
}

.sidebar__menu :deep(.el-menu-item:hover) {
  background: rgba(255, 255, 255, 0.07);
}

.sidebar__foot {
  padding: 14px 18px 18px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.sidebar__foot-line {
  font-size: 11px;
  color: #9db0d0;
}

.sidebar__foot-line--dim {
  color: #64769a;
}

.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  height: 60px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 22px;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--kt-border);
  position: sticky;
  top: 0;
  z-index: 10;
}

.topbar__toggle {
  color: var(--kt-text-secondary);
}

.topbar__title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.topbar__page {
  font-size: 16px;
  font-weight: 600;
}

.topbar__right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 14px;
}

.topbar__user {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  color: var(--kt-text);
  outline: none;
}

.topbar__avatar {
  background: linear-gradient(135deg, var(--kt-primary), var(--kt-accent));
  font-size: 12px;
}

.topbar__name {
  font-size: 13.5px;
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.content {
  flex: 1;
  min-width: 0;
}

@media (max-width: 900px) {
  .sidebar {
    width: 64px;
  }
  .brand__text,
  .sidebar__foot {
    display: none;
  }
}
</style>
