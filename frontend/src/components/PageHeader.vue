<script setup lang="ts">
import { useRouter } from 'vue-router'

withDefaults(
  defineProps<{
    title: string
    subtitle?: string
    back?: boolean
  }>(),
  { subtitle: '', back: false },
)

const router = useRouter()
</script>

<template>
  <div class="page-header">
    <el-button v-if="back" text class="page-header__back" @click="router.back()">
      <el-icon><ArrowLeft /></el-icon>
      返回
    </el-button>
    <div class="page-header__text">
      <h1>{{ title }}</h1>
      <p v-if="subtitle">{{ subtitle }}</p>
    </div>
    <div class="page-header__actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 18px;
  flex-wrap: wrap;
}

.page-header__back {
  margin-top: 2px;
  color: var(--kt-text-secondary);
}

.page-header__text h1 {
  font-size: 20px;
  letter-spacing: 0.2px;
}

.page-header__text p {
  margin: 6px 0 0;
  color: var(--kt-text-muted);
  font-size: 13px;
  line-height: 1.6;
}

.page-header__actions {
  margin-left: auto;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
</style>
