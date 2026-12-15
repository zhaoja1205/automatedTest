/**
 * 执行耗时格式化。
 *
 * 单条用例耗时通常只有几秒到几分钟，和整次执行记录的格式分开：
 * 小于 1 秒的用例显示 “< 1s”，避免四舍五入成 0s 看起来像没有执行。
 */
export function formatDurationSeconds(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) {
    return '-'
  }
  if (seconds < 1) {
    return '< 1s'
  }
  const total = Math.floor(seconds)
  const hrs = Math.floor(total / 3600)
  const mins = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hrs > 0) {
    return `${hrs}h ${mins}m`
  }
  if (mins > 0) {
    return `${mins}m ${secs}s`
  }
  return `${seconds.toFixed(1)}s`
}

/** 草稿中所有用例的累计耗时（秒） */
export function sumCaseDuration(
  cases: Array<{ duration_seconds?: number | null }>,
): number {
  return cases.reduce((total, item) => {
    const value = item.duration_seconds
    return total + (
      Number.isFinite(value) && (value ?? 0) > 0 ? Number(value) : 0
    )
  }, 0)
}
