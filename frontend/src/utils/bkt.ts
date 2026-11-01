/**
 * BKT 的前端只读镜像。
 *
 * 仅用于两处：Mock 层模拟"作答后掌握度变化"，以及页面展示 `next_p_correct`。
 * 真正的掌握度计算永远在后端 engine（backend/src/ktrack/engine/bkt.py），
 * 前端不产生权威数值 —— 这条边界写进 docs/04 与 PR 说明。
 */

export interface BktParams {
  p_init: number
  p_learn: number
  p_guess: number
  p_slip: number
  p_forget: number
}

export const defaultBktParams: BktParams = {
  p_init: 0.3,
  p_learn: 0.2,
  p_guess: 0.2,
  p_slip: 0.1,
  p_forget: 0,
}

export function predictCorrect(pKnow: number, params: BktParams): number {
  return pKnow * (1 - params.p_slip) + (1 - pKnow) * params.p_guess
}

/** 后验 + 学习/遗忘转移，对应 bkt.py 的 update_once */
export function updateMastery(
  pKnow: number,
  observedCorrect: boolean,
  params: BktParams = defaultBktParams,
): number {
  const hit = observedCorrect ? 1 - params.p_slip : params.p_slip
  const miss = observedCorrect ? params.p_guess : 1 - params.p_guess
  const evidence = pKnow * hit + (1 - pKnow) * miss
  const posterior = evidence > 0 ? (pKnow * hit) / evidence : pKnow
  return posterior * (1 - params.p_forget) + (1 - posterior) * params.p_learn
}

/**
 * 组卷抽题的确定性伪随机：同一份条件 + 同一个种子得到同一份卷子，
 * 保证答辩时"再点一次结果一样"，与后端固定种子的取向一致。
 */
export function seedFrom(text: string): number {
  let hash = 2166136261
  for (let i = 0; i < text.length; i += 1) {
    hash ^= text.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  return hash >>> 0
}

export function mulberry32(seed: number): () => number {
  let state = seed
  return () => {
    state |= 0
    state = (state + 0x6d2b79f5) | 0
    let t = Math.imul(state ^ (state >>> 15), 1 | state)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
