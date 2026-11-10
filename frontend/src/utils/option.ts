/** 选项文本与后端原始字符串的归一化（C 复审：编辑后不能回写旧 raw） */
export interface RawOption {
  key: string
  text: string
  raw?: string
}

export function optionLine(option: RawOption): string {
  const text = option.text.trim()
  const composed = `${option.key}. ${text}`
  const raw = option.raw?.trim()
  if (!raw) return composed
  // raw 只在「文本未被改动」时可信；一旦编辑过就丢弃，避免把旧值发回后端
  if (raw === composed || raw === text) return raw
  return composed
}
