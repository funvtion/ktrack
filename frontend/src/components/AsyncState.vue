<script setup lang="ts">
withDefaults(
  defineProps<{
    loading: boolean
    error?: string
    empty?: boolean
    emptyText?: string
    rows?: number
  }>(),
  { error: '', empty: false, emptyText: '暂无数据', rows: 5 },
)

defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="loading" class="async-state">
    <el-skeleton :rows="rows" animated />
  </div>

  <el-result
    v-else-if="error"
    icon="error"
    title="加载失败"
    :sub-title="error"
    class="async-state async-state--error"
  >
    <template #extra>
      <el-button type="primary" plain @click="$emit('retry')">重试</el-button>
    </template>
  </el-result>

  <div v-else-if="empty" class="async-state">
    <slot name="empty">
      <el-empty :description="emptyText" :image-size="90" />
    </slot>
  </div>

  <slot v-else />
</template>

<style scoped>
.async-state {
  padding: 8px 0;
}

.async-state--error {
  padding: 12px 0 24px;
}
</style>
