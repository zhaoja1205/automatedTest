/**
 * 生成测试用例模块 API。
 */
import api from './axios'
import type {
  PlatformConfigParseResult,
  SensorConfigParseResult,
  SourceScanResult,
  UnitModuleDivisionResult,
  UnitTestScaffoldResult,
} from '../types/casegen'
import type {
  UnitScriptResult,
  UnitTestReport,
  UnitTestTree,
} from '../types/unitRun'
import type { UnitReport, UnitReportRequest } from '../types/unitReport'

/** 读取并解析平台配置文件（predev_mixgroup_platform.json） */
export const parsePlatformConfig = (path: string) =>
  api.post<PlatformConfigParseResult>(
    '/casegen/platform-config/parse',
    { path },
    { timeout: 30000 },
  )

/**
 * 读取并解析 sensor 配置文件（如 imx623.json）。
 * paths 支持一次读取多个文件，单个文件内可包含多个 imageSensors。
 */
export const parseSensorConfig = (paths: string[]) =>
  api.post<SensorConfigParseResult>(
    '/casegen/sensor-config/parse',
    { paths },
    { timeout: 30000 },
  )

/**
 * 扫描被测源码目录：由后端直接读取本机目录，识别其中的代码文件。
 * 不会上传或复制源码，仅返回文件清单与统计。
 */
export const scanSourceDirectory = (path: string) =>
  api.post<SourceScanResult>(
    '/casegen/unit-test/source-scan',
    { path },
    { timeout: 60000 },
  )

/** 把选中的被测文件交给 AI 划分三级 Module（类别 → 器件 → 文件） */
export const divideUnitModules = (data: {
  directory: string
  files: string[]
  /** 保留字段兼容旧接口；AI 划分不做缓存，每次都会真实请求模型 */
  force_refresh?: boolean
}) =>
  api.post<UnitModuleDivisionResult>(
    '/casegen/unit-test/divide-modules',
    data,
    { timeout: 180000 },
  )

/**
 * 按当前三级 Module 划分，为每个源文件生成固定测试目录模板。
 * 只复制固定模板（tools / mirror / Makefile / 空白 gtest 文件 / stubs / run.sh），
 * 不分析源码内容；已存在的文件不会被覆盖。
 */
export const generateUnitTestScaffold = (data: {
  source_directory: string
  test_directory: string
  modules: Array<{
    category: string
    devices: Array<{ name: string; files: string[] }>
  }>
  files: string[]
  unassigned_files?: string[]
}) =>
  api.post<UnitTestScaffoldResult>(
    '/casegen/unit-test/generate-scaffold',
    data,
    { timeout: 300000 },
  )

/**
 * 扫描单元测试目录：识别 类别 / 器件 / 用例 分层与每个用例的 doc/ 报告摘要。
 * 目录在后端机器上解析。
 */
export const scanUnitTestTree = (directory: string) =>
  api.post<UnitTestTree>(
    '/casegen/unit-test/scan',
    { directory },
    { timeout: 60000 },
  )

/**
 * 运行单个用例：执行用例目录内的 run.sh（build + gtest + coverage），
 * 返回退出码、运行日志与解析后的 doc/ 报告。
 */
export const runUnitTestCase = (data: {
  case_directory: string
  extra_includes?: string
  extra_defines?: string
}) =>
  api.post<UnitScriptResult>(
    '/casegen/unit-test/run',
    data,
    { timeout: 960000 },
  )

/** 清除单个用例的构建产物与报告产物（build/ 与 doc/）。 */
export const clearUnitTestCase = (caseDirectory: string) =>
  api.post<UnitScriptResult>(
    '/casegen/unit-test/clear',
    { case_directory: caseDirectory },
    { timeout: 300000 },
  )

/** 解析单个用例 doc/ 下的 gtest XML、覆盖率与未覆盖报告。 */
export const getUnitTestReport = (caseDirectory: string) =>
  api.get<UnitTestReport>(
    '/casegen/unit-test/report',
    { params: { case_directory: caseDirectory }, timeout: 60000 },
  )

/** 读取 doc/ 下单个产物文件内容（日志 / XML / Markdown 在线预览）。 */
export const getUnitTestArtifactText = (caseDirectory: string, name: string) =>
  api.post<string>(
    '/casegen/unit-test/artifact-text',
    { case_directory: caseDirectory, name },
    { timeout: 30000, responseType: 'text' },
  )

/** 生成单元测试报告：按源文件解析 CASE_BEGIN 用例表并关联 gtest 结果。 */
export const buildUnitTestReport = (data: UnitReportRequest) =>
  api.post<UnitReport>(
    '/casegen/unit-report/build',
    data,
    { timeout: 120000 },
  )

/** 导出单元测试报告 Excel（汇总 + 每个源文件一张表）。 */
export const exportUnitTestReport = (data: UnitReportRequest) =>
  api.post<Blob>(
    '/casegen/unit-report/export',
    data,
    { timeout: 300000, responseType: 'blob' },
  )

/** 下载未覆盖报告：整合所有单元的 doc/UNCOVERED_REPORT.md 为一份 Markdown。 */
export const exportUncoveredReport = (data: UnitReportRequest) =>
  api.post<Blob>(
    '/casegen/unit-report/export-uncovered',
    data,
    { timeout: 300000, responseType: 'blob' },
  )

/** 下载产物压缩包：测试用例/报告文档、coverage HTML 覆盖率文件、未覆盖报告。 */
export const exportUnitTestArtifacts = (data: UnitReportRequest) =>
  api.post<Blob>(
    '/casegen/unit-report/export-artifacts',
    data,
    { timeout: 300000, responseType: 'blob' },
  )

/** 导出请求体 */
export interface ExportCasesPayload {
  platform_name: string
  basic_info: Record<string, string>
  cases: Array<Record<string, string>>
}

/** 导出响应 */
export interface ExportCasesResponse {
  message: string
  download_url: string
  filename: string
  case_count: number
}

/** 导出生成的测试用例为 Excel */
export const exportCases = (data: ExportCasesPayload) =>
  api.post<ExportCasesResponse>(
    '/casegen/export-cases',
    data,
    { timeout: 60000 },
  )

/** 下载已导出的文件 */
export const downloadExportedFile = (filename: string) => {
  const url = `/api/casegen/download/${encodeURIComponent(filename)}`
  window.open(url, '_blank')
}
