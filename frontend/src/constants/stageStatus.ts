/**
 * 阶段与用例状态统一常量（P4，方案 §6.7）。
 *
 * 状态颜色 / 中文名集中在这里，避免各页面各写一套。
 */

export type StageKey = 'swe1' | 'swe2' | 'swe3' | 'swe4' | 'swe5' | 'swe6'

export const STAGE_KEYS: StageKey[] = ['swe1', 'swe2', 'swe3', 'swe4', 'swe5', 'swe6']

export const STAGE_LABELS: Record<StageKey, string> = {
  swe1: 'SWE.1 需求',
  swe2: 'SWE.2 架构',
  swe3: 'SWE.3 详设',
  swe4: 'SWE.4 单元',
  swe5: 'SWE.5 集成',
  swe6: 'SWE.6 软测',
}

export const STAGE_SHORT_LABELS: Record<StageKey, string> = {
  swe1: '需求',
  swe2: '架构',
  swe3: '详设',
  swe4: '单元',
  swe5: '集成',
  swe6: '软测',
}

export type StageStatus = 'disabled' | 'empty' | 'partial' | 'ready' | 'blocked'

export const STAGE_STATUS_META: Record<StageStatus, { label: string; color: string; bg: string }> = {
  disabled: { label: '未启用', color: '#8c8c8c', bg: '#f0f0f0' },
  empty: { label: '未开始', color: '#8c8c8c', bg: '#fafafa' },
  partial: { label: '进行中', color: '#d48806', bg: '#fffbe6' },
  ready: { label: '完成', color: '#389e0d', bg: '#f6ffed' },
  blocked: { label: '受阻', color: '#cf1322', bg: '#fff1f0' },
}

export function stageStatusMeta(status?: string) {
  return STAGE_STATUS_META[(status || 'empty') as StageStatus] || STAGE_STATUS_META.empty
}

/** 用例 / 结果状态统一中文名（大小写不敏感） */
export const RESULT_STATUS_LABELS: Record<string, string> = {
  PASS: '通过',
  FAIL: '失败',
  NT: '未测试',
  NA: '不适用',
  BLOCK: '阻塞',
  PENDING: '待确认',
  UNRESOLVED: 'Unresolved',
  HWMISMATCH: 'HwMismatch',
}

export const RESULT_STATUS_COLORS: Record<string, string> = {
  PASS: 'success',
  FAIL: 'error',
  NT: 'default',
  NA: 'default',
  BLOCK: 'warning',
  PENDING: 'processing',
  UNRESOLVED: 'warning',
  HWMISMATCH: 'warning',
}

export function resultStatusLabel(status?: string): string {
  const key = (status || 'NT').toUpperCase()
  return RESULT_STATUS_LABELS[key] || status || 'NT'
}

export function resultStatusColor(status?: string): string {
  const key = (status || 'NT').toUpperCase()
  return RESULT_STATUS_COLORS[key] || 'default'
}

/** 执行记录整体状态（finished / stopped / failed）统一文案与色值 */
export const RUN_STATUS_LABELS: Record<string, string> = {
  finished: '已完成',
  stopped: '已停止',
  failed: '失败',
}

export const RUN_STATUS_COLORS: Record<string, string> = {
  finished: 'success',
  stopped: 'warning',
  failed: 'error',
}

export function runStatusLabel(status?: string): string {
  const key = (status || '').toLowerCase()
  return RUN_STATUS_LABELS[key] || status || '-'
}

export function runStatusColor(status?: string): string {
  const key = (status || '').toLowerCase()
  return RUN_STATUS_COLORS[key] || 'default'
}

/** 阶段在项目工作台里的路由名 */
export const STAGE_ROUTES: Record<string, string> = {
  swe1: 'swe1', swe2: 'swe2', swe3: 'swe3',
  swe4: 'swe4', swe5: 'swe5', swe6: 'swe6', trace: 'trace',
}
