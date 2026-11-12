/** 选项文本与后端原始字符串的归一化 */
export interface RawOption {
  key: string
  text: string
  raw?: string
}

export function optionLine(option: RawOption): string {
  const text = option.text.trim()
  const raw = option.raw?.trim()
  if (raw) {
    const parsed = /^([A-Za-z])[.、)]\s*(.*)$/.exec(raw)
    const rawText = parsed ? parsed[2].trim() : raw
    const rawKey = parsed ? parsed[1].toUpperCase() : ''
    // 文本未改动：原样保留后端字符串（含 A、 / A) 等旧分隔符）
    if (rawText === text && (!rawKey || rawKey === option.key)) return raw
    if (raw === text) return raw
  }
  return `${option.key}. ${text}`
}
