<script setup lang="ts">
import { computed } from 'vue'
import type { MasteryLevel } from '@/api'
import { classifyMastery, levelColor, percent } from '@/utils/format'

const props = withDefaults(
  defineProps<{
    value: number | null
    showBar?: boolean
    digits?: number
  }>(),
  { showBar: false, digits: 0 },
)

const level = computed<MasteryLevel>(() => classifyMastery(props.value ?? 0))
const color = computed(() => (props.value === null ? '#8a94a6' : levelColor[level.value]))
const text = computed(() => (props.value === null ? '无数据' : `${level.value} ${percent(props.value, props.digits)}`))
</script>

<template>
  <div class="mastery">
    <el-tag
      size="small"
      effect="light"
      :style="{ color, backgroundColor: `${color}14`, borderColor: `${color}55` }"
    >
      {{ text }}
    </el-tag>
    <div v-if="showBar && value !== null" class="mastery__track">
      <div class="mastery__bar" :style="{ width: `${value * 100}%`, backgroundColor: color }" />
    </div>
  </div>
</template>

<style scoped>
.mastery {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.mastery__track {
  width: 62px;
  height: 5px;
  border-radius: 99px;
  background: #eef1f7;
  overflow: hidden;
}

.mastery__bar {
  height: 100%;
  border-radius: 99px;
  transition: width 0.35s ease;
}
</style>
