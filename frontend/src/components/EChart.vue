<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import type { EChartsOption } from 'echarts'

const props = withDefaults(
  defineProps<{
    option: EChartsOption
    height?: string
    empty?: boolean
    emptyText?: string
  }>(),
  { height: '300px', empty: false, emptyText: '暂无数据' },
)

const container = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
let observer: ResizeObserver | null = null

function render(): void {
  if (props.empty || !container.value) return
  if (!chart) {
    chart = echarts.init(container.value)
  }
  chart.setOption(props.option, true)
}

function resize(): void {
  chart?.resize()
}

onMounted(() => {
  render()
  observer = new ResizeObserver(resize)
  if (container.value) observer.observe(container.value)
})

watch(
  () => props.option,
  () => render(),
  { deep: true },
)

watch(
  () => props.empty,
  async (empty) => {
    if (empty) {
      chart?.dispose()
      chart = null
      return
    }
    await nextTick()
    render()
  },
)

onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="echart">
    <el-empty v-if="empty" :description="emptyText" :image-size="70" :style="{ height }" />
    <div v-else ref="container" class="echart__canvas" :style="{ height }" />
  </div>
</template>

<style scoped>
.echart {
  width: 100%;
}

.echart__canvas {
  width: 100%;
}
</style>
