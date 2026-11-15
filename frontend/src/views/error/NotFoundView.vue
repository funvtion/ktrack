<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <div class="not-found">
    <div class="not-found__code">404</div>
    <h1>页面走丢了</h1>
    <p>地址可能已经变更，或者这个功能还没有实现。</p>
    <div class="not-found__actions">
      <el-button type="primary" @click="router.replace('/dashboard')">回到工作台</el-button>
      <el-button @click="router.back()">返回上一页</el-button>
    </div>
  </div>
</template>

<style scoped>
.not-found {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  background: var(--kt-bg);
  text-align: center;
  padding: 40px 20px;
}

.not-found__code {
  font-size: 96px;
  font-weight: 800;
  line-height: 1;
  color: #d7deea;
  letter-spacing: 4px;
}

.not-found h1 {
  font-size: 21px;
}

.not-found p {
  margin: 8px 0 0;
  color: var(--kt-text-secondary);
}

.not-found__actions {
  margin-top: 22px;
  display: flex;
  gap: 12px;
}
</style>
