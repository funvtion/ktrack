<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { officialAttemptApi, type OfficialAttemptHistoryItem } from '@/api'
import { useSessionStore } from '@/stores/session'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const session = useSessionStore()
const router = useRouter()
const loading = ref(true)
const error = ref('')
const rows = ref<OfficialAttemptHistoryItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)

async function load(): Promise<void> {
  if (!session.user?.id) return
  loading.value = true
  error.value = ''
  try {
    const data = await officialAttemptApi.history(session.user.id, page.value, pageSize.value)
    rows.value = data.items
    total.value = data.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '正式历史加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="正式作答历史" subtitle="每个发布版本仅一次正式成绩；退出目标班后仍可查看本人既有结果。" />

    <AsyncState :loading="loading" :error="error" :empty="!rows.length && !loading" empty-text="还没有正式作答记录" @retry="load">
      <el-table :data="rows" stripe>
        <el-table-column prop="title" label="发布试卷" min-width="260" />
        <el-table-column label="版本" width="100">
          <template #default="{ row }"><span class="kt-mono">{{ row.publication_id.slice(0, 8) }}…</span></template>
        </el-table-column>
        <el-table-column prop="total_score" label="成绩" width="100" />
        <el-table-column prop="submitted_at" label="提交时间" width="200" />
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button text type="primary" @click="router.push(`/student/official-result/${row.attempt_id}`)">查看结果</el-button>
          </template>
        </el-table-column>
      </el-table>
    </AsyncState>

    <div v-if="total > pageSize" class="pager">
      <el-pagination v-model:current-page="page" :page-size="pageSize" :total="total" layout="prev, pager, next" @current-change="load" />
    </div>
  </div>
</template>

<style scoped>
.pager {
  display: flex;
  justify-content: center;
  margin-top: 16px;
}
</style>
