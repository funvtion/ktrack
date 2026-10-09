<script setup lang="ts">
import { ref } from 'vue'
import { replay, type ReplayResult } from './api/client'

// 联调靶子端点：整班序列重放。W2 起换成真实登录与刷题流程。
const observations = ref('1,1,0,1,0,1,1,1\n0,0,1,0,1,1,0,1')
const result = ref<ReplayResult | null>(null)
const error = ref('')
const loading = ref(false)

async function run() {
  loading.value = true
  error.value = ''
  try {
    const sequences = observations.value
      .split('\n')
      .map((line) => line.split(',').map((token) => Number(token.trim())))
      .filter((sequence) => sequence.length > 0)
    result.value = await replay(sequences)
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="page">
    <h1>KTrack · 知识追踪引擎联调</h1>
    <p class="hint">
      每行一个学生的作答序列，1 为答对、0 为答错。该页面只证明前后端与算法链路打通，
      正式界面在 W1–W3 按模块替换。
    </p>

    <textarea v-model="observations" rows="6" class="input" spellcheck="false" />
    <button :disabled="loading" class="run" @click="run">{{ loading ? '计算中…' : '重放并更新掌握度' }}</button>
    <p v-if="error" class="error">{{ error }}</p>

    <section v-if="result">
      <h2>最终掌握度</h2>
      <table>
        <tr v-for="(value, index) in result.final_mastery" :key="index">
          <td>学生 {{ index }}</td>
          <td>{{ value.toFixed(4) }}</td>
          <td>下一步答对概率 {{ result.next_p_correct[index].toFixed(4) }}</td>
        </tr>
      </table>
      <p class="meta">{{ result.n_students }} 名学生 × {{ result.n_steps }} 步</p>
    </section>
  </main>
</template>

<style scoped>
.page {
  max-width: 720px;
  margin: 3rem auto;
  padding: 0 1rem;
  font-family: system-ui, 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
.hint {
  color: #666;
  font-size: 0.9rem;
}
.input {
  width: 100%;
  font-family: ui-monospace, Consolas, monospace;
  padding: 0.6rem;
}
.run {
  margin-top: 0.8rem;
  padding: 0.5rem 1.2rem;
  cursor: pointer;
}
.error {
  color: #c0392b;
}
table {
  margin-top: 1rem;
  border-collapse: collapse;
}
td {
  padding: 0.3rem 0.8rem;
  border-bottom: 1px solid #eee;
}
.meta {
  color: #888;
  font-size: 0.85rem;
}
</style>
