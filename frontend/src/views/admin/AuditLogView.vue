<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { adminApi, type Role } from '@/api'
import type { AdminAuditLog as AuditLog } from '@/api/adminTypes'
import { formatDateTime, roleLabel } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const loading = ref(true)
const error = ref('')
const rows = ref<AuditLog[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(12)
let requestId = 0

const filters = reactive({
  actor: '',
  action: '',
  range: [] as string[],
})

async function load(): Promise<void> {
  const currentRequest = ++requestId
  loading.value = true
  error.value = ''
  try {
    const [from, to] = filters.range ?? []
    const result = await adminApi.auditLogs({
      page: page.value,
      size: size.value,
      actor: filters.actor || undefined,
      action: filters.action || undefined,
      from: from || undefined,
      to: to || undefined,
    })
    if (currentRequest !== requestId) return
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    if (currentRequest === requestId) error.value = err instanceof Error ? err.message : '审计日志加载失败'
  } finally {
    if (currentRequest === requestId) loading.value = false
  }
}

function resetFilters(): void {
  filters.actor = ''
  filters.action = ''
  filters.range = []
  page.value = 1
  void load()
}

function roleText(role: Role | 'system' | null): string {
  if (!role) return '角色未记录'
  return role === 'system' ? '系统' : roleLabel[role]
}

function actionLabel(action: string): string {
  const map: Record<string, string> = {
    'auth.login': '登录',
    'user.role.update': '调整角色',
    'user.disable': '停用账号',
    'class.create': '创建班级',
    'question.create': '新增题目',
    'question.delete': '删除题目',
    'question.import': '批量导入题目',
    'test.publish': '发布试卷',
    'params.update': '修改参数',
    'attempt.submit': '提交作答',
    'seed.run': '执行种子',
    'system.start': '服务启动',
  }
  return map[action] ?? action
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="审计日志" subtitle="查询数据库已有日志；本包记录角色变更，其他业务由对应模块接入。历史角色与结果缺失时显示未记录。">
      <template #actions>
        <el-button @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <section class="kt-card kt-card--pad">
      <div class="filters">
        <el-input v-model="filters.actor" placeholder="操作者姓名或用户名" clearable class="filters__item" @keyup.enter="page = 1; load()" />
        <el-input v-model="filters.action" placeholder="动作，如 params.update" clearable class="filters__item" @keyup.enter="page = 1; load()" />
        <el-date-picker
          v-model="filters.range"
          type="daterange"
          value-format="YYYY-MM-DD"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          class="filters__date"
        />
        <el-button type="primary" plain @click="page = 1; load()">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </div>

      <AsyncState
        :loading="loading"
        :error="error"
        :empty="!rows.length && !loading"
        empty-text="没有匹配的日志"
        @retry="load"
      >
        <el-table :data="rows" size="default">
          <el-table-column label="时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作者" width="150">
            <template #default="{ row }">
              <div class="actor">
                <strong>{{ row.actor_name }}</strong>
                <el-tag size="small" effect="plain">
                  {{ roleText(row.actor_role) }}
                </el-tag>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="动作" width="150">
            <template #default="{ row }">
              <div class="action-cell">
                <span>{{ actionLabel(row.action) }}</span>
                <span class="kt-mono action-code">{{ row.action }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="对象" width="150">
            <template #default="{ row }">
              <span class="kt-muted">{{ row.object_type }}</span>
              <span v-if="row.object_id" class="kt-mono object-id">{{ row.object_id }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="detail" label="详情" min-width="240" show-overflow-tooltip />
          <el-table-column label="结果" width="90">
            <template #default="{ row }">
              <el-tag size="small" :type="row.result === 'success' ? 'success' : row.result === 'failure' ? 'danger' : 'info'">
                {{ row.result === 'success' ? '成功' : row.result === 'failure' ? '失败' : '未记录' }}
              </el-tag>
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
      class="audit-alert"
      type="info"
      :closable="false"
      show-icon
      title="日志保留与敏感字段"
      description="日期按北京时间筛选，包含结束日。详情仅展示允许的角色、状态和数量摘要，不直接返回原始 JSON。"
    />
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}

.filters__item {
  width: 180px;
}

.filters__date {
  width: 260px;
}

.actor {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
}

.action-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.action-code {
  font-size: 10.5px;
  color: var(--kt-text-muted);
}

.object-id {
  margin-left: 6px;
  font-size: 11px;
  color: var(--kt-text-muted);
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.audit-alert {
  margin-top: 16px;
}
</style>
