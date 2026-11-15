<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { adminApi, type ProviderName, type SystemParams } from '@/api'
import { defaultBktParams, predictCorrect, type BktParams } from '@/utils/bkt'
import { percent } from '@/utils/format'
import AsyncState from '@/components/AsyncState.vue'
import PageHeader from '@/components/PageHeader.vue'

const loading = ref(true)
const error = ref('')
const saving = ref(false)

const form = reactive<SystemParams>({
  thresholds: { mastered: 0.8, basic: 0.6, unstable: 0.4 },
  bkt: { ...defaultBktParams },
  llm_provider: 'template',
  rate_limit_per_minute: 120,
})

const previewMastery = ref(0.5)

const issues = computed(() => {
  const list: string[] = []
  if (form.bkt.p_guess >= 1 - form.bkt.p_slip) {
    list.push('p_guess 必须小于 1 − p_slip，否则答对无法区分是否掌握。')
  }
  if (form.bkt.p_learn + form.bkt.p_forget > 1) {
    list.push('p_learn + p_forget 不得超过 1，否则掌握度更新不再单调。')
  }
  if (!(form.thresholds.mastered > form.thresholds.basic && form.thresholds.basic > form.thresholds.unstable)) {
    list.push('掌握度分档阈值必须严格递减：熟练 > 基本掌握 > 不稳定。')
  }
  const values = [
    form.bkt.p_init,
    form.bkt.p_learn,
    form.bkt.p_guess,
    form.bkt.p_slip,
    form.bkt.p_forget,
  ]
  if (values.some((value) => value < 0 || value > 1)) list.push('BKT 五个参数都必须在 [0, 1]。')
  if (form.rate_limit_per_minute < 10) list.push('限频阈值过低，会导致正常翻页也被限流。')
  return list
})

const canSave = computed(() => issues.value.length === 0)

const preview = computed(() => {
  const params: BktParams = { ...form.bkt }
  return { correct: predictCorrect(previewMastery.value, params) }
})

const providerOptions: { value: ProviderName; label: string; disabled?: boolean }[] = [
  { value: 'template', label: 'TemplateProvider（默认，零外网）' },
  { value: 'cassette', label: 'CassetteProvider（JSONL 磁带回放）' },
  { value: 'openai', label: 'OpenAI 兼容（预留，未启用）', disabled: true },
]

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const data = await adminApi.params()
    form.thresholds = { ...data.thresholds }
    form.bkt = { ...data.bkt }
    form.llm_provider = data.llm_provider
    form.rate_limit_per_minute = data.rate_limit_per_minute
  } catch (err) {
    error.value = err instanceof Error ? err.message : '参数加载失败'
  } finally {
    loading.value = false
  }
}

async function save(): Promise<void> {
  if (!canSave.value) {
    ElMessage.error('存在不合法的参数，请先修正')
    return
  }
  saving.value = true
  try {
    const data = await adminApi.updateParams({
      thresholds: { ...form.thresholds },
      bkt: { ...form.bkt },
      llm_provider: form.llm_provider,
      rate_limit_per_minute: Number(form.rate_limit_per_minute),
    })
    ElMessage.success('参数已保存并立即生效')
    form.thresholds = { ...data.thresholds }
    form.bkt = { ...data.bkt }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

function resetDefaults(): void {
  form.thresholds = { mastered: 0.8, basic: 0.6, unstable: 0.4 }
  form.bkt = { ...defaultBktParams }
  form.llm_provider = 'template'
  form.rate_limit_per_minute = 120
  ElMessage.info('已恢复出厂默认值，仍需点击「保存」才会生效')
}

onMounted(load)
</script>

<template>
  <div class="kt-page">
    <PageHeader title="系统参数" subtitle="掌握度分档阈值与 BKT 参数会直接影响学情口径和推荐排序；修改属于危险操作，会写审计日志。">
      <template #actions>
        <el-button @click="resetDefaults">恢复默认</el-button>
        <el-button type="primary" :loading="saving" :disabled="!canSave" @click="save">保存并生效</el-button>
      </template>
    </PageHeader>

    <AsyncState :loading="loading" :error="error" @retry="load">
      <el-alert
        v-if="issues.length"
        type="error"
        :closable="false"
        show-icon
        class="issues"
        title="当前参数不满足约束，无法保存"
      >
        <ul class="issue-list">
          <li v-for="issue in issues" :key="issue">{{ issue }}</li>
        </ul>
      </el-alert>

      <div class="param-layout">
        <section class="kt-card kt-card--pad">
          <div class="kt-section-title">掌握度分档阈值</div>
          <p class="hint">阈值同时用于学生端标签颜色、教师端学情矩阵与导出 CSV，三处必须同一口径。</p>
          <div class="threshold-row">
            <div class="threshold-item">
              <span class="dot" :style="{ background: '#22c55e' }" />
              <span>熟练</span>
              <el-input-number v-model="form.thresholds.mastered" :min="0.1" :max="0.99" :step="0.05" :precision="2" />
            </div>
            <div class="threshold-item">
              <span class="dot" :style="{ background: '#2f6bff' }" />
              <span>基本掌握</span>
              <el-input-number v-model="form.thresholds.basic" :min="0.1" :max="0.95" :step="0.05" :precision="2" />
            </div>
            <div class="threshold-item">
              <span class="dot" :style="{ background: '#f59e0b' }" />
              <span>不稳定</span>
              <el-input-number v-model="form.thresholds.unstable" :min="0.05" :max="0.9" :step="0.05" :precision="2" />
            </div>
          </div>

          <el-divider />

          <div class="kt-section-title">BKT 五参数</div>
          <p class="hint">与 backend/src/ktrack/engine/bkt.py 的 BktParams 一致。参数改变只影响后续作答，历史快照不重算（除非触发重建）。</p>

          <el-form label-position="top" class="param-form">
            <div class="param-grid">
              <el-form-item label="p_init 初始掌握概率">
                <el-input-number v-model="form.bkt.p_init" :min="0" :max="1" :step="0.05" :precision="2" class="full" />
              </el-form-item>
              <el-form-item label="p_learn 学习转移概率">
                <el-input-number v-model="form.bkt.p_learn" :min="0" :max="1" :step="0.05" :precision="2" class="full" />
              </el-form-item>
              <el-form-item label="p_guess 猜对概率">
                <el-input-number v-model="form.bkt.p_guess" :min="0" :max="1" :step="0.05" :precision="2" class="full" />
              </el-form-item>
              <el-form-item label="p_slip 滑倒概率">
                <el-input-number v-model="form.bkt.p_slip" :min="0" :max="1" :step="0.05" :precision="2" class="full" />
              </el-form-item>
              <el-form-item label="p_forget 遗忘概率">
                <el-input-number v-model="form.bkt.p_forget" :min="0" :max="1" :step="0.05" :precision="2" class="full" />
              </el-form-item>
            </div>
          </el-form>

          <el-divider />

          <div class="kt-section-title">解析 Provider 与限频</div>
          <el-form label-position="top">
            <el-form-item label="默认 Provider">
              <el-select v-model="form.llm_provider" class="full">
                <el-option
                  v-for="item in providerOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                  :disabled="item.disabled"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="每分钟请求上限">
              <el-input-number v-model="form.rate_limit_per_minute" :min="10" :max="6000" :step="10" class="full" />
            </el-form-item>
          </el-form>
        </section>

        <aside class="param-side">
          <div class="kt-card kt-card--pad">
            <div class="kt-section-title">参数影响预览</div>
            <p class="hint">给定当前掌握度，按当前参数预测下一次答对的概率。</p>
            <div class="preview-value">{{ percent(preview.correct, 1) }}</div>
            <el-slider v-model="previewMastery" :min="0" :max="1" :step="0.05" show-tooltip />
            <p class="kt-muted preview-caption">掌握度 {{ percent(previewMastery) }} 时的预测答对概率</p>

            <el-divider />

            <div class="risk-list">
              <p><strong>调高 p_learn：</strong>掌握度上升更快，学生更容易看到"已掌握"。</p>
              <p><strong>调高 p_guess：</strong>答对的信息量下降，掌握度更保守。</p>
              <p><strong>调高 p_slip：</strong>答错的惩罚变轻，错题判定更宽松。</p>
            </div>
          </div>

          <div class="kt-card kt-card--pad">
            <div class="kt-section-title">约束说明</div>
            <ul class="constraints">
              <li>p_guess &lt; 1 − p_slip：否则答对与掌握无关。</li>
              <li>p_learn + p_forget ≤ 1：否则掌握度更新非单调。</li>
              <li>0 ≤ 每个概率 ≤ 1。</li>
              <li>分档阈值严格递减。</li>
            </ul>
            <p class="kt-muted constraints__note">
              这些约束在后端 BktParams.__post_init__ 中同样强制，前端校验只是提前暴露问题。
            </p>
          </div>
        </aside>
      </div>
    </AsyncState>
  </div>
</template>

<style scoped>
.param-layout {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(300px, 1fr);
  gap: 16px;
  align-items: start;
}

@media (max-width: 1050px) {
  .param-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

.issues {
  margin-bottom: 16px;
}

.issue-list {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12.5px;
  line-height: 1.8;
}

.hint {
  margin: -6px 0 14px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--kt-text-muted);
}

.threshold-row {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}

.threshold-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--kt-text-secondary);
}

.dot {
  width: 9px;
  height: 9px;
  border-radius: 3px;
}

.param-form :deep(.el-form-item) {
  margin-bottom: 14px;
}

.param-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 0 16px;
}

.param-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.preview-value {
  font-size: 38px;
  font-weight: 750;
  color: var(--kt-primary);
  line-height: 1.1;
  margin: 6px 0 4px;
}

.preview-caption {
  margin: 0;
  font-size: 11.5px;
}

.risk-list p {
  margin: 0 0 8px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--kt-text-secondary);
}

.constraints {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--kt-text-muted);
}

.constraints__note {
  margin: 10px 0 0;
  font-size: 11.5px;
  line-height: 1.65;
}

.full {
  width: 100%;
}
</style>
