<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { attemptApi, type AttemptHistoryItem } from '@/api'
import { useSessionStore } from '@/stores/session'
import { formatDateTime, percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatCard from '@/components/StatCard.vue'

const session = useSessionStore()

const loading = ref(true)
const error = ref('')
const rows = ref<AttemptHistoryItem[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(10)

const averageAccuracy = computed(() => {
  if (!rows.value.length) return 0
  return rows.value.reduce((sum, row) => sum + row.accuracy, 0) / rows.value.length
})
const bestScore = computed(() => {
  if (!rows.value.length) return 0
  return Math.max(...rows.value.map((row) => Math.round(row.accuracy * 100)))
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await attemptApi.history(session.user?.id ?? '', page.value, size.value)
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '作答历史加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="作答历史" subtitle="按提交时间倒序分页。判分明细只在提交当次会话保留，历史记录展示总分与正确率。">
      <template #actions>
        <el-button @click="load">刷新</el-button>
      </template>
    </PageHeader>

    <div class="kt-grid kt-grid--3 history-stats">
      <StatCard label="累计作答" :value="total" unit="次" tone="primary" />
      <StatCard label="平均正确率" :value="percent(averageAccuracy, 1)" tone="success" hint="当前页统计" />
      <StatCard label="单次最高正确率" :value="`${bestScore}%`" tone="warning" hint="当前页统计" />
    </div>

    <section class="kt-card kt-card--pad">
      <AsyncState
        :loading="loading"
        :error="error"
        :empty="!rows.length && !loading"
        empty-text="还没有作答记录，去课程里选一份试卷开始吧"
        @retry="load"
      >
        <el-table :data="rows" stripe>
          <el-table-column prop="test_title" label="试卷" min-width="220" show-overflow-tooltip />
          <el-table-column label="得分" width="120">
            <template #default="{ row }">
              <strong>{{ row.score }}</strong>
              <span class="kt-muted"> / {{ row.total_score }}</span>
            </template>
          </el-table-column>
          <el-table-column label="正确率" width="160">
            <template #default="{ row }">
              <div class="accuracy">
                <el-progress
                  :percentage="Math.round(row.accuracy * 100)"
                  :stroke-width="6"
                  :show-text="false"
                  :color="row.accuracy >= 0.8 ? '#22c55e' : row.accuracy >= 0.6 ? '#2f6bff' : '#f59e0b'"
                />
                <span>{{ percent(row.accuracy, 1) }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="评价" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.accuracy >= 0.8 ? 'success' : row.accuracy >= 0.6 ? 'primary' : 'warning'">
                {{ row.accuracy >= 0.8 ? '优秀' : row.accuracy >= 0.6 ? '及格' : '待加强' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="提交时间" width="180">
            <template #default="{ row }">{{ formatDateTime(row.submitted_at) }}</template>
          </el-table-column>
        </el-table>
      </AsyncState>

      <div v-if="total > size" class="history-pager">
        <el-pagination
          v-model:current-page="page"
          :page-size="size"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="load"
        />
      </div>
    </section>
  </div>
</template>

<style scoped>
.history-stats {
  margin-bottom: 16px;
}

.accuracy {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--kt-text-muted);
}

.accuracy :deep(.el-progress) {
  flex: 1;
}

.history-pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
