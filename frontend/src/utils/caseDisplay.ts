/**
 * 用例展示相关的公共常量与格式化函数。
 *
 * 执行测试页的用例表格与单条用例详情页共用，保证两处的状态文案、
 * 可编辑状态选项与「实际结果」文本规则完全一致。
 */
import type { TestCase } from '../types'
import { extractAiEvidence, parseRemark } from './remarkDisplay'

/** 状态统一按大写比较；空状态视为 NT */
export const normalizeCaseStatus = (status?: string) => (status || 'NT').toUpperCase()

/** 手动编辑测试状态的可选值；value 为写回工作簿 / 后端使用的标准写法 */
export const STATUS_EDIT_OPTIONS = [
  { value: 'Pass', label: 'Pass', color: 'green' },
  { value: 'Fail', label: 'Fail', color: 'red' },
  { value: 'NT', label: 'NT', color: 'default' },
  { value: 'NA', label: 'NA', color: 'default' },
  { value: 'BLOCK', label: 'BLOCK', color: 'orange' },
  { value: 'Review', label: '待确认', color: 'blue' },
]

export const STATUS_EDIT_LABELS: Record<string, string> = Object.fromEntries(
  STATUS_EDIT_OPTIONS.map((option) => [option.value, option.label]),
)

/** 把界面上的状态统一成下拉菜单的可选值（RUNNING 等非手动状态原样返回） */
export const canonicalCaseStatus = (status?: string): string => {
  const normalized = normalizeCaseStatus(status)
  return STATUS_EDIT_OPTIONS.find(
    (option) => option.value.toUpperCase() === normalized,
  )?.value || normalized
}

/** 状态 Tag 配色（与用例表格状态列一致） */
export const STATUS_TAG_COLORS: Record<string, string> = {
  Pass: 'green',
  Fail: 'red',
  NT: 'default',
  BLOCK: 'orange',
  NA: 'default',
  Running: 'processing',
  Review: 'blue',
}

/** 用例唯一键：case_key 为空时用 Sheet:行号:用例ID 兜底，避免按重复 case_id 误选 */
export const resolveCaseKey = (testCase: TestCase): string =>
  testCase.case_key
  || `${testCase.source_sheet}:${testCase.row_number}:${testCase.case_id}`

/** 「实际结果」展示文本：优先 BUG 列，其次备注中的 AI 区块，最后原样备注 */
export const getCaseResultText = (record: TestCase): string => {
  const parsed = parseRemark(record.remarks)
  const judgmentText = record.judgment?.trim() || ''
  if (judgmentText) {
    // BUG 列（judgment）按设计只保留状态与判定理由，不含证据行。
    // 重新判定后 judgment 会被写入并覆盖备注展示，这里把 AI 证据补回来，
    // 避免原来可见的「AI证据」行消失。
    const evidenceLines = record.ai_evidence?.length
      ? record.ai_evidence
      : extractAiEvidence(record.remarks)
    const missingEvidence = (evidenceLines || [])
      .map((line) => line.trim())
      .filter((line) => line && !judgmentText.includes(line))
    if (missingEvidence.length > 0) {
      return `${judgmentText}\nAI证据:\n${missingEvidence.map((line) => `- ${line}`).join('\n')}`
    }
    return judgmentText
  }
  return parsed.valid ? parsed.aiText : (record.remarks || 'NT')
}
