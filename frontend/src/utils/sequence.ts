/**
 * 整班作答序列解析（重放页专用）。
 *
 * 设计原则：**绝不把缺失/非法输入静默转成 0**。
 * 旧实现用 `.map(Number)`，`Number('') === 0`，导致 `1,,0` 被当成"答错"参与 BKT 更新，
 * 掌握度曲线因此不可信。这里逐项校验并给出「第几行第几列」的可定位报错。
 */

export interface ParseSuccess {
  ok: true
  sequences: number[][]
  students: number
  steps: number
}

export interface ParseFailure {
  ok: false
  message: string
  line?: number
  column?: number
}

export type ParseResult = ParseSuccess | ParseFailure

/** 单次重放的上限，避免误粘贴大量数据把浏览器卡死（后端另有自己的限制） */
export const MAX_STUDENTS = 1000
export const MAX_STEPS = 1000

function fail(message: string, line?: number, column?: number): ParseFailure {
  return { ok: false, message, line, column }
}

export function parseObservations(text: string): ParseResult {
  const normalized = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n')

  if (!normalized.trim()) {
    return fail('请输入作答序列：每行一个学生，用英文逗号分隔 0 / 1')
  }

  const lines = normalized.split('\n')

  // 尾部空行（粘贴时常见）直接忽略；中间的空行仍然报错，不静默跳过
  while (lines.length && lines[lines.length - 1].trim() === '') {
    lines.pop()
  }

  if (!lines.length) {
    return fail('请输入作答序列：每行一个学生，用英文逗号分隔 0 / 1')
  }
  if (lines.length > MAX_STUDENTS) {
    return fail(`学生数 ${lines.length} 超过上限 ${MAX_STUDENTS}`)
  }

  const sequences: number[][] = []
  let width = -1

  for (let index = 0; index < lines.length; index += 1) {
    const lineNo = index + 1
    const line = lines[index]

    if (!line.trim()) {
      return fail(`第 ${lineNo} 行为空行，请删除或填写 0 / 1`, lineNo)
    }

    const tokens = line.split(',')
    if (tokens.length > MAX_STEPS) {
      return fail(`第 ${lineNo} 行有 ${tokens.length} 项，超过单行上限 ${MAX_STEPS}`, lineNo)
    }

    if (width === -1) {
      width = tokens.length
    } else if (tokens.length !== width) {
      return fail(
        `第 ${lineNo} 行有 ${tokens.length} 项，与第 1 行的 ${width} 项不一致（所有学生序列长度必须相同）`,
        lineNo,
      )
    }

    const row: number[] = []
    for (let colIndex = 0; colIndex < tokens.length; colIndex += 1) {
      const columnNo = colIndex + 1
      const value = tokens[colIndex].trim()

      if (value === '') {
        return fail(
          `第 ${lineNo} 行第 ${columnNo} 项为空（形如 1,,0）。缺失项不会被当作 0，请补全后再提交`,
          lineNo,
          columnNo,
        )
      }
      if (value !== '0' && value !== '1') {
        return fail(
          `第 ${lineNo} 行第 ${columnNo} 项为「${value}」，只允许 0（答错）或 1（答对）`,
          lineNo,
          columnNo,
        )
      }
      row.push(Number(value))
    }

    sequences.push(row)
  }

  return { ok: true, sequences, students: sequences.length, steps: width }
}
