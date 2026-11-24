<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import { adminApi, type Role } from '@/api'
import type { AdminUserRow as AdminUser } from '@/api/adminTypes'
import { useSessionStore } from '@/stores/session'
import { formatDate, roleLabel, roleOptions, roleTagType } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const loading = ref(true)
const error = ref('')
const rows = ref<AdminUser[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(10)
const changingId = ref('')
const session = useSessionStore()
const router = useRouter()
let requestId = 0

const filters = reactive({ keyword: '', role: '' })

async function load(): Promise<void> {
  const currentRequest = ++requestId
  loading.value = true
  error.value = ''
  try {
    const result = await adminApi.users({
      page: page.value,
      size: size.value,
      keyword: filters.keyword || undefined,
      role: (filters.role || undefined) as Role | undefined,
    })
    if (currentRequest !== requestId) return
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    if (currentRequest === requestId) error.value = err instanceof Error ? err.message : '用户列表加载失败'
  } finally {
    if (currentRequest === requestId) loading.value = false
  }
}

function roleTagOf(role: Role): 'success' | 'primary' | 'danger' {
  return roleTagType[role]
}

function roleText(role: Role): string {
  return roleLabel[role]
}

async function changeRole(user: AdminUser, value: unknown): Promise<void> {
  const role = String(value) as Role
  if (changingId.value || !role || (user.roles.length === 1 && user.roles[0] === role)) return
  try {
    await ElMessageBox.confirm(
      `将「${user.display_name}」的全部现有角色替换为「${roleLabel[role]}」？该用户下次请求即按新角色鉴权。${user.id === session.user?.id ? '你正在修改自己的角色，将离开管理员页面。' : ''}`,
      '调整角色',
      { type: 'warning', confirmButtonText: '确认调整' },
    )
  } catch {
    return
  }
  try {
    changingId.value = user.id
    const updated = await adminApi.setRole(user.id, role)
    user.roles = updated.roles
    ElMessage.success('角色已更新')
    if (user.id === session.user?.id) {
      await session.fetchMe()
      await router.replace('/courses')
    } else {
      page.value = 1
      await load()
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '更新失败')
  } finally {
    changingId.value = ''
  }
}

function resetFilters(): void {
  filters.keyword = ''
  filters.role = ''
  page.value = 1
  void load()
}

watch(
  () => filters.role,
  () => {
    page.value = 1
    void load()
  },
)

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="用户与角色" subtitle="三种角色：学生、教师、管理员。角色变更属于敏感操作，会写入审计日志。">
      <template #actions>
        <el-button @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <section class="kt-card kt-card--pad">
      <div class="filters">
        <el-input
          v-model="filters.keyword"
          placeholder="搜索用户名或姓名"
          clearable
          class="filters__search"
          @keyup.enter="page = 1; load()"
          @clear="page = 1; load()"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-select v-model="filters.role" placeholder="全部角色" clearable class="filters__item">
          <el-option v-for="item in roleOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <el-button @click="resetFilters">重置</el-button>
        <span class="kt-muted filters__count">共 {{ total }} 个账号</span>
      </div>

      <AsyncState
        :loading="loading"
        :error="error"
        :empty="!rows.length && !loading"
        empty-text="没有匹配的账号"
        @retry="load"
      >
        <el-table :data="rows" size="default">
          <el-table-column label="账号" min-width="200">
            <template #default="{ row }">
              <div class="user-cell">
                <el-avatar :size="30" class="user-cell__avatar">{{ row.display_name.slice(0, 1) }}</el-avatar>
                <div>
                  <strong>{{ row.display_name }}</strong>
                  <p class="kt-mono">{{ row.username }}</p>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="当前角色" width="130">
            <template #default="{ row }">
              <el-tag v-for="role in row.roles" :key="role" :type="roleTagOf(role)" size="small" effect="light">
                {{ roleText(role) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="所属班级" min-width="160">
            <template #default="{ row }">
              <span v-if="!row.classes.length" class="kt-muted">—</span>
              <template v-else>
                <el-tag v-for="name in row.classes" :key="name" size="small" effect="plain" class="class-tag">
                  {{ name }}
                </el-tag>
              </template>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="row.is_active ? 'success' : 'info'">
                {{ row.is_active ? '正常' : '已停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="注册时间" width="120">
            <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="调整角色" width="150" fixed="right">
            <template #default="{ row }">
              <el-select
                :model-value="row.roles[0]"
                size="small"
                :disabled="!row.is_active || Boolean(changingId)"
                :loading="changingId === row.id"
                @change="changeRole(row, $event)"
              >
                <el-option v-for="item in roleOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </template>
          </el-table-column>
        </el-table>
      </AsyncState>

      <div v-if="total > size" class="pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="size"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="load"
        />
      </div>
    </section>

    <el-alert
      class="role-alert"
      type="warning"
      :closable="false"
      show-icon
      title="权限变更的影响面"
      description="角色变更后，前端的路由守卫与后端 RBAC 依赖都会按新角色判定；管理员入口不会因为知道 URL 就可用。停用账号的会话在下次请求时返回 401。"
    />
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}

.filters__search {
  width: 240px;
}

.filters__item {
  width: 150px;
}

.filters__count {
  margin-left: auto;
  font-size: 12.5px;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.user-cell__avatar {
  background: linear-gradient(135deg, #2f6bff, #14b8a6);
  font-size: 12px;
}

.user-cell p {
  margin: 2px 0 0;
  font-size: 11.5px;
  color: var(--kt-text-muted);
}

.class-tag {
  margin-right: 4px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.role-alert {
  margin-top: 16px;
}
</style>
