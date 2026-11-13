<script setup lang="ts">
import { computed } from 'vue'
import type { QuestionType } from '@/api'
import { questionTypeLabel } from '@/utils/format'

const props = defineProps<{ type: QuestionType }>()

const tone: Record<QuestionType, 'primary' | 'success' | 'warning' | 'info'> = {
  single_choice: 'primary',
  multiple_choice: 'success',
  true_false: 'warning',
  fill_blank: 'info',
}

const label = computed(() => questionTypeLabel[props.type] ?? props.type)
const type = computed(() => tone[props.type] ?? 'info')
</script>

<template>
  <el-tag size="small" :type="type" effect="plain">{{ label }}</el-tag>
</template>
