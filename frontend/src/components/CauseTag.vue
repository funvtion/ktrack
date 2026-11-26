<script setup lang="ts">
import { computed } from 'vue'
import type { CauseCode } from '@/api'
import { causeLabel } from '@/utils/format'

const props = defineProps<{
  cause: CauseCode | null
}>()

const tone: Record<CauseCode, 'danger' | 'warning' | 'info' | 'success' | 'primary'> = {
  unmastered: 'danger',
  prerequisite_gap: 'warning',
  slip: 'info',
  lucky_guess: 'success',
  trap: 'primary',
  calculation: 'warning',
  reading: 'info',
}

const text = computed(() => (props.cause ? causeLabel[props.cause] : '未归类'))
const type = computed(() => (props.cause ? tone[props.cause] : 'info'))
</script>

<template>
  <el-tag size="small" :type="type" :effect="cause ? 'light' : 'plain'">
    {{ text }}
  </el-tag>
</template>
