<script setup lang="ts">
import { computed } from 'vue'
import { useSessionStore } from '@/stores/session'
import { formatDate, roleLabel, roleTagType } from '@/utils/format'
import PageHeader from '@/components/PageHeader.vue'

const session = useSessionStore()

const user = computed(() => session.user)
const initials = computed(() => (user.value?.display_name ?? 'U').slice(0, 1))
</script>

<template>
  <div class="kt-page">
    <PageHeader title="个人资料" subtitle="账号信息与所属班级。修改口令接口属于 M1 范围，尚未冻结，因此本页不提供假入口。" />

    <div class="kt-grid kt-grid--2">
      <section class="kt-card kt-card--pad">
        <div class="profile__head">
          <el-avatar :size="58" class="profile__avatar">{{ initials }}</el-avatar>
          <div>
            <h2>{{ user?.display_name }}</h2>
            <p class="kt-mono">{{ user?.username }}</p>
            <div class="profile__roles">
              <el-tag
                v-for="role in user?.roles ?? []"
                :key="role"
                :type="roleTagType[role]"
                size="small"
                effect="light"
              >
                {{ roleLabel[role] }}
              </el-tag>
            </div>
          </div>
        </div>

        <el-descriptions :column="1" border class="profile__desc">
          <el-descriptions-item label="用户 ID">
            <span class="kt-mono">{{ user?.id }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="账号状态">
            <el-tag :type="user?.is_active ? 'success' : 'info'" size="small">
              {{ user?.is_active ? '正常' : '已停用' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="注册时间">{{ formatDate(user?.created_at) }}</el-descriptions-item>
        </el-descriptions>
      </section>

      <section class="kt-card kt-card--pad">
        <div class="kt-section-title">我的班级</div>
        <el-empty v-if="!user?.classes.length" description="还没有加入任何班级" :image-size="80">
          <template #description>
            <p>还没有加入任何班级</p>
            <p class="kt-muted">学生在「课程与知识点」页凭邀请码加入班级。</p>
          </template>
        </el-empty>
        <div v-else class="profile__classes">
          <div v-for="cls in user.classes" :key="cls.id" class="profile__class">
            <div>
              <strong>{{ cls.name }}</strong>
              <p>{{ cls.course_name }}</p>
            </div>
            <el-button text type="primary" @click="$router.push(`/courses/${cls.course_id}`)">
              查看课程
            </el-button>
          </div>
        </div>

        <el-divider />

        <div class="kt-section-title">账号安全</div>
        <el-alert
          type="info"
          :closable="false"
          show-icon
          title="口令修改与令牌管理由后端 M1 提供"
          description="POST /api/v1/auth/refresh 与 /logout 已纳入契约；修改口令接口未冻结前，本页不放置无法工作的按钮。"
        />
      </section>
    </div>
  </div>
</template>

<style scoped>
.profile__head {
  display: flex;
  gap: 16px;
  align-items: center;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--kt-border);
  margin-bottom: 18px;
}

.profile__avatar {
  background: linear-gradient(135deg, var(--kt-primary), var(--kt-accent));
  font-size: 20px;
}

.profile__head h2 {
  font-size: 18px;
}

.profile__head p {
  margin: 4px 0 8px;
  font-size: 12.5px;
  color: var(--kt-text-muted);
}

.profile__roles {
  display: flex;
  gap: 6px;
}

.profile__desc :deep(.el-descriptions__label) {
  width: 96px;
  color: var(--kt-text-muted);
}

.profile__classes {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.profile__class {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border: 1px solid var(--kt-border);
  border-radius: 10px;
  background: #fbfcfe;
}

.profile__class p {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--kt-text-muted);
}
</style>
