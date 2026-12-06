<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { isMockMode, learningApi, type RecommendItem } from '@/api'
import { causeLabel } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import MasteryTag from '@/components/MasteryTag.vue'
import PageHeader from '@/components/PageHeader.vue'
import QuestionTypeTag from '@/components/QuestionTypeTag.vue'

const router = useRouter()

const loading = ref(true)
const error = ref('')
const pool = ref<RecommendItem[]>([])
const offset = ref(0)
const batchSize = 3
const ignored = ref<Set<string>>(new Set())

const candidates = computed(() => pool.value.filter((item) => !ignored.value.has(item.knowledge_id)))
const visible = computed(() => {
  const filtered = candidates.value
  if (!filtered.length) return []
  const start = offset.value % filtered.length
  return Array.from({ length: Math.min(batchSize, filtered.length) },
    (_, index) => filtered[(start + index) % filtered.length])
})

const providerLabel = computed(() => {
  const provider = pool.value[0]?.provider
  if (provider === 'cassette') return 'CassetteProvider 回放'
  if (provider === 'openai') return 'OpenAI 兼容（未启用）'
  return 'TemplateProvider 模板生成'
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    pool.value = await learningApi.recommend(9)
    offset.value = 0
  } catch (err) {
    error.value = err instanceof Error ? err.message : '推荐加载失败'
  } finally {
    loading.value = false
  }
}

function nextBatch(): void {
  if (!candidates.value.length) return
  offset.value = (offset.value + batchSize) % candidates.value.length
}

function ignoreKnowledge(item: RecommendItem): void {
  ignored.value = new Set([...ignored.value, item.knowledge_id])
  offset.value = 0
  ElMessage.info(`已忽略「${item.knowledge_name}」，本次会话不再推荐`)
}

function openCoursePapers(courseId: string): void {
  void router.push(isMockMode
    ? { name: 'course-detail', params: { id: courseId } }
    : { name: 'student-publications', query: { course_id: courseId } })
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader
      title="推荐练习"
      subtitle="优先练习已解锁且掌握度较低的知识点，按错因和难度选择未做过的题。"
    >
      <template #actions>
        <el-button @click="nextBatch">换一批</el-button>
        <el-button :loading="loading" @click="load">重新计算</el-button>
      </template>
    </PageHeader>

    <el-alert type="info" :closable="false" show-icon class="recommend-alert">
      <template #title>
        解析文本来源：<strong>{{ providerLabel }}</strong>
        <span class="kt-muted">（离线生成，可直接使用）</span>
      </template>
    </el-alert>

    <AsyncState
      :loading="loading"
      :error="error"
      :empty="!visible.length && !loading"
      empty-text="当前没有可推荐的题目：可能已掌握全部薄弱知识点，或已忽略所有推荐"
      @retry="load"
    >
      <div class="recommend-grid">
        <article v-for="item in visible" :key="item.question.id" class="rec-card kt-card">
          <div class="rec-card__head">
            <div class="rec-card__tags">
              <QuestionTypeTag :type="item.question.question_type" />
              <el-tag size="small" type="info" effect="plain">难度 {{ item.difficulty }}/5</el-tag>
            </div>
            <MasteryTag :value="item.mastery" show-bar />
          </div>

          <h3 class="rec-card__knowledge">{{ item.knowledge_name }}</h3>
          <p class="rec-card__stem">{{ item.question.stem }}</p>

          <div class="rec-card__reason">
            <div class="rec-card__reason-head">
              <el-tag size="small" type="warning" effect="plain">
                {{ causeLabel[item.reason_code] }}
              </el-tag>
              <span class="kt-muted">推荐依据</span>
            </div>
            <p>{{ item.reason }}</p>
            <div class="rec-card__provider">
              <el-icon><Cpu /></el-icon>
              {{ item.provider === 'template' ? '模板生成' : item.provider }}
              <span class="kt-muted">· 置信分 {{ item.score }}</span>
            </div>
          </div>

          <div class="rec-card__foot">
            <el-button text type="info" size="small" @click="ignoreKnowledge(item)">忽略该知识点</el-button>
            <el-button type="primary" size="small" @click="openCoursePapers(item.question.course_id)">
              查看课程试卷
            </el-button>
          </div>
        </article>
      </div>
    </AsyncState>

    <p class="recommend-note kt-muted">
      推荐卡片提供题面和练习建议。正式作答请从课程试卷中选择教师已发布的整卷。
    </p>
  </div>
</template>

<style scoped>
.recommend-alert {
  margin-bottom: 16px;
}

.recommend-alert :deep(.el-alert__title) {
  font-size: 12.5px;
  line-height: 1.7;
}

.recommend-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 16px;
}

.rec-card {
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  transition: all 0.18s ease;
}

.rec-card:hover {
  box-shadow: var(--kt-shadow);
  transform: translateY(-2px);
}

.rec-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.rec-card__tags {
  display: flex;
  gap: 6px;
}

.rec-card__knowledge {
  font-size: 15px;
}

.rec-card__stem {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.8;
}

.rec-card__reason {
  padding: 12px 14px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px dashed var(--kt-border);
}

.rec-card__reason-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
}

.rec-card__reason p {
  margin: 8px 0 0;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--kt-text-secondary);
}

.rec-card__provider {
  margin-top: 10px;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--kt-text-muted);
}

.rec-card__foot {
  margin-top: auto;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.recommend-note {
  margin-top: 18px;
  font-size: 12px;
  line-height: 1.75;
}
</style>
