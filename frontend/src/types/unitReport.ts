/**
 * 单元测试报告：每个源文件一张表，字段来自用例代码中的 CASE_BEGIN 注释，
 * 实际输出 / 判定结论来自 doc/test_results.xml。
 */
export interface UnitReportRow {
  case_no: string
  design_id: string
  unit: string
  function: string
  suite: string
  case_name: string
  design_method: string
  test_method: string
  precondition: string
  environment: string
  case_type: string
  priority: string
  test_input: string
  expected_result: string
  actual_output: string
  conclusion: string
  remark: string
  tester: string
  test_date: string
  source_line: number | null
}

export interface UnitReportCoverageMetric {
  pct: number | null
  hit: number
  total: number
}

export interface UnitReportCoverage {
  lines: UnitReportCoverageMetric
  functions: UnitReportCoverageMetric
  branches: UnitReportCoverageMetric
}

export interface UnitReportFileTotals {
  cases: number
  passed: number
  failed: number
  skipped: number
  not_run: number
}

export interface UnitReportFile {
  directory: string
  relative_directory: string
  test_file: string
  unit: string
  source_file: string
  has_report: boolean
  report_generated_at: string | null
  /** 缺少 CASE_BEGIN / TEST 宏时的提示 */
  warning: string
  /** doc/coverage_summary.txt 的行 / 函数 / 分支覆盖率 */
  coverage: UnitReportCoverage | null
  rows: UnitReportRow[]
  totals: UnitReportFileTotals
}

export interface UnitReportTotals extends UnitReportFileTotals {
  files: number
}

export interface UnitReport {
  directory: string
  generated_at: string
  tester: string
  test_date: string
  environment: string
  files: UnitReportFile[]
  totals: UnitReportTotals
}

export interface UnitReportRequest {
  directory: string
  tester?: string
  test_date?: string
  environment?: string
  /** 只下载用例表格：去掉 Summary results of software 与 Software Unit Verfication A */
  cases_only?: boolean
}
