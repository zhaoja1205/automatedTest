/**
 * 单元测试执行模块类型。
 *
 * 对应后端 /api/casegen/unit-test/scan、/run、/clear、/report 的返回结构。
 */

/** 覆盖率指标（行 / 函数 / 分支通用） */
export interface UnitCoverageMetric {
  /** 百分比，无数据时为 null */
  pct: number | null
  hit: number
  total: number
}

/** lcov 中单个函数的覆盖情况 */
export interface UnitCoverageFunction {
  name: string
  line: number
  calls: number
  covered: boolean
}

/** lcov 中单个源文件的覆盖明细 */
export interface UnitCoverageFile {
  source_file: string
  source_path: string
  lines: UnitCoverageMetric
  functions: UnitCoverageMetric
  branches: UnitCoverageMetric
  function_details: UnitCoverageFunction[]
}

/** coverage_summary.txt + coverage_uut.info 的解析结果 */
export interface UnitCoverage {
  summary: {
    lines: UnitCoverageMetric
    functions: UnitCoverageMetric
    branches: UnitCoverageMetric
  } | null
  summary_text: string
  files: UnitCoverageFile[]
}

/** gtest 单个用例 */
export interface UnitGtestCase {
  name: string
  classname: string
  file: string
  line: number | null
  status: 'passed' | 'failed' | 'skipped' | 'unknown'
  time_ms: number
  failure_type: string
  failure_message: string
}

export interface UnitGtestSuite {
  name: string
  tests: number
  cases: UnitGtestCase[]
}

export interface UnitGtestTotals {
  tests: number
  passed: number
  failed: number
  skipped: number
  errors: number
  disabled: number
  duration_ms: number
}

/** test_results.xml 解析结果 */
export interface UnitTestResults {
  exists: boolean
  name: string
  timestamp: string | null
  totals: UnitGtestTotals
  suites: UnitGtestSuite[]
}

/** UNCOVERED_REPORT.md 解析结果 */
export interface UnitUncoveredReport {
  exists: boolean
  path: string
  columns: string[]
  rows: Record<string, string>[]
  count: number
  text: string
  modified_at: string | null
}

/** doc/ 下的单个产物 */
export interface UnitArtifactInfo {
  name: string
  relative_path: string
  size: number
  modified_at: string | null
  kind: 'log' | 'xml' | 'text' | 'coverage' | 'markdown' | 'html' | 'other'
  url: string | null
}

/** 用例 doc/ 的完整报告 */
export interface UnitTestReport {
  case_directory: string
  generated_at: string | null
  test_results: UnitTestResults | null
  coverage: UnitCoverage | null
  uncovered_report: UnitUncoveredReport
  artifacts: UnitArtifactInfo[]
  html_report: {
    exists: boolean
    relative_path: string
    url: string | null
  }
}

/** 用例列表中的报告摘要 */
export interface UnitCaseSummary {
  has_report: boolean
  generated_at: string | null
  tests: number
  passed: number
  failed: number
  skipped: number
  lines_pct: number | null
  functions_pct: number | null
  branches_pct: number | null
  uncovered_count: number
  html_report_exists: boolean
}

/** 单个用例目录 */
export interface UnitTestCaseInfo {
  name: string
  /** 去掉编号后的显示名，例如 CNvMMax96717F */
  label: string
  /** Module 编号，例如 1.1.2 */
  number: string
  category: string
  category_number: string
  device: string
  device_number: string
  directory: string
  relative_directory: string
  has_script: boolean
  script: string | null
  has_makefile: boolean
  doc_directory: string
  doc_exists: boolean
  source_files: string[]
  test_files: {
    name: string
    size: number
    lines: number
    /** 仍是空占位（0 字节或只有空白字符） */
    is_empty: boolean
    modified_at: string | null
  }[]
  summary: UnitCaseSummary
  last_modified: string | null
}

export interface UnitTestDevice {
  name: string
  number: string
  label: string
  cases: UnitTestCaseInfo[]
}

export interface UnitTestCategory {
  name: string
  number: string
  label: string
  devices: UnitTestDevice[]
}

/** 测试目录扫描结果 */
export interface UnitTestTree {
  directory: string
  /** 访问产物 / lcov HTML 的目录 token */
  root_token: string
  categories: UnitTestCategory[]
  totals: {
    case_count: number
    script_count: number
    report_count: number
    tests: number
    passed: number
    failed: number
    skipped: number
    uncovered: number
  }
  scanned_at: string | null
}

/** 执行 / 清除脚本的结果 */
export interface UnitScriptResult {
  success: boolean
  exit_code: number
  timed_out: boolean
  duration_ms: number
  log: string
  script?: string
  removed?: string[]
  report: UnitTestReport
}
