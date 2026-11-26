import type { ErrorStats } from '@/api/types'
import { causeLabel } from './format'

/** 未归类错题也占饼图面积，使图表分母与服务端 total 一致。 */
export function causePieData(stats: ErrorStats | null): { name: string; value: number }[] {
  const data = (stats?.by_cause ?? [])
    .filter((item) => item.count > 0)
    .map((item) => ({ name: causeLabel[item.cause], value: item.count }))
  const unclassified = (stats?.total ?? 0) - data.reduce((sum, item) => sum + item.value, 0)
  if (unclassified > 0) data.push({ name: '未归类', value: unclassified })
  return data
}
