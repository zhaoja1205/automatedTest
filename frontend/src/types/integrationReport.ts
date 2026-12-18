/**
 * 集成测试报告：用例字段来自 test_*.cpp 中的 CASE_BEGIN 注释，
 * 实际结果来自 doc/test_results.xml。
 */
export interface IntegrationReportRow {
  case_no: string
  suite: string
  api: string
  case_id: string
  case_name: string
  case_type: string
  test_method: string
  design_method: string
  precondition: string
  procedure: string
  expected_result: string
  actual_result: string
  conclusion: string
  remark: string
  automation: string
  module: string
  version_record: string
  created_by: string
  architecture_id: string
  comments: string
  tester: string
  test_date: string
  software_version: string
  source_file: string
  source_line: number | null
}

export interface IntegrationReportCoverageMetric {
  pct: number | null
  hit: number
  total: number
}

export interface IntegrationReportCoverage {
  lines: IntegrationReportCoverageMetric
  functions: IntegrationReportCoverageMetric
  branches: IntegrationReportCoverageMetric
}

export interface IntegrationReportFileTotals {
  cases: number
  passed: number
  failed: number
  skipped: number
  executed: number
  not_run: number
}

export interface IntegrationReportFile {
  directory: string
  relative_directory: string
  test_file: string
  unit: string
  source_file: string
  has_report: boolean
  report_generated_at: string | null
  warning: string
  coverage: IntegrationReportCoverage | null
  rows: IntegrationReportRow[]
  totals: IntegrationReportFileTotals
}

export interface IntegrationReportTotals extends IntegrationReportFileTotals {
  files: number
}

export interface IntegrationReport {
  directory: string
  generated_at: string
  tester: string
  test_date: string
  environment: string
  software_version: string
  files: IntegrationReportFile[]
  rows: IntegrationReportRow[]
  totals: IntegrationReportTotals
}

export interface IntegrationReportRequest {
  directory: string
  tester?: string
  test_date?: string
  software_version?: string
}
