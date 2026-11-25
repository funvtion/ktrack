import type { M4Page, OfficialAttemptHistoryItem } from '@/api'

/**
 * 按发布版本查找本人正式成绩。
 *
 * 历史接口可能不止一页；只查前 100 条会让较早成绩无法找回。
 * 调用方传入当前账号/发布的操作上下文校验，分页响应回来后若上下文已变化，
 * 立即停止，避免旧账号的查询结果跳转新账号页面。
 */
export async function findAttemptByPublication(
  fetchPage: (page: number, pageSize: number) => Promise<M4Page<OfficialAttemptHistoryItem>>,
  publicationId: string,
  isCurrent: () => boolean,
  pageSize = 100,
  maxPages = 100,
): Promise<OfficialAttemptHistoryItem | null> {
  for (let page = 1; page <= maxPages; page += 1) {
    const data = await fetchPage(page, pageSize)
    if (!isCurrent()) return null
    const found = data.items.find((item) => item.publication_id === publicationId)
    if (found) return found
    if (data.items.length < pageSize) return null
    if (data.total > 0 && page * pageSize >= data.total) return null
  }
  return null
}
