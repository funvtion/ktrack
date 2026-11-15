<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useSessionStore } from '@/stores/session'
import { roleLabel } from '@/utils/format'

const router = useRouter()
const session = useSessionStore()

const currentRole = computed(() => roleLabel[session.primaryRole])

async function switchAccount(): Promise<void> {
  await session.logout()
  await router.replace({ name: 'login' })
}
</script>

<template>
  <div class="error-page">
    <div class="error-page__code">403</div>
    <h1>没有访问权限</h1>
    <p>
      你当前的角色是
      <el-tag size="small" effect="light">{{ currentRole }}</el-tag>
      ，该页面仅向其他角色开放。若这是误判，请联系管理员调整角色。
    </p>
    <div class="error-page__actions">
      <el-button type="primary" @click="router.replace('/dashboard')">回到工作台</el-button>
      <el-button @click="switchAccount">切换账号</el-button>
    </div>
    <p class="error-page__hint">
      越权访问在前端由路由守卫拦截，在后端由 RBAC 依赖返回 403；两处都必须拒绝，缺一不可。
    </p>
  </div>
</template>

<style scoped>
.error-page {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 40px 20px;
  background: var(--kt-bg);
}

.error-page__code {
  font-size: 96px;
  font-weight: 800;
  line-height: 1;
  letter-spacing: 4px;
  background: linear-gradient(135deg, var(--kt-primary), var(--kt-accent));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.error-page h1 {
  margin-top: 12px;
  font-size: 22px;
}

.error-page p {
  max-width: 520px;
  margin: 12px auto 0;
  color: var(--kt-text-secondary);
  line-height: 1.8;
  font-size: 13.5px;
}

.error-page__actions {
  margin-top: 24px;
  display: flex;
  gap: 12px;
}

.error-page__hint {
  margin-top: 28px;
  font-size: 12px;
  color: var(--kt-text-muted);
}
</style>
