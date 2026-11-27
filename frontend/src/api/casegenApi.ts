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
  /** 点击「重新划分」时跳过 AI 结果缓存 */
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
