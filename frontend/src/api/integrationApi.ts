/**
 * 集成测试模块 API。
 *
 * 集成测试不划分 Module：扫描源码、勾选文件后，把所有所选源文件
 * 生成到一个集成测试目录；执行阶段调用独立的 /integration-test 接口。
 */
import api from './axios'
import type {
  IntegrationHeaderScanResult,
  IntegrationTestScaffoldResult,
  SourceScanResult,
} from '../types/casegen'
import type {
  UnitScriptResult,
  UnitTestReport,
  UnitTestTree,
} from '../types/unitRun'
import type {
  IntegrationReport,
  IntegrationReportRequest,
} from '../types/integrationReport'

/** 扫描集成测试被测源码目录 */
export const scanIntegrationSourceDirectory = (path: string) =>
  api.post<SourceScanResult>(
    '/casegen/integration-test/source-scan',
    { path },
    { timeout: 60000 },
  )

/**
 * 校验手动添加的额外头文件扫描路径，返回规范化后的路径与头文件数量。
 * 头文件与源码不在同一仓库时，在生成套件前用该接口确认路径有效。
 */
export const scanIntegrationHeaderPaths = (paths: string[]) =>
  api.post<IntegrationHeaderScanResult>(
    '/casegen/integration-test/header-scan',
    { paths },
    { timeout: 60000 },
  )

/**
 * 把所选源文件作为一个集成测试套件，生成到指定测试目录。
 * mirror 保留源文件相对路径，并包含同主文件名头文件及 #include 命中的头文件；
 * 额外头文件扫描路径中的头文件复制到 mirror/extra_headers/ 下。
 */
export const generateIntegrationTestScaffold = (data: {
  source_directory: string
  test_directory: string
  files: string[]
  /** 是否扫描并复制头文件（默认 true；关闭后 mirror 只包含所选源文件） */
  copy_headers?: boolean
  header_scan_paths?: string[]
}) =>
  api.post<IntegrationTestScaffoldResult>(
    '/casegen/integration-test/generate-scaffold',
    data,
    { timeout: 300000 },
  )

/** 扫描集成测试目录：识别集成测试套件与产物摘要。 */
export const scanIntegrationTestTree = (directory: string) =>
  api.post<UnitTestTree>(
    '/casegen/integration-test/scan',
    { directory },
    { timeout: 60000 },
  )

/** 运行单个集成测试用例：执行 run.sh（build + gtest）。 */
export const runIntegrationTestCase = (data: {
  case_directory: string
  extra_includes?: string
  extra_defines?: string
}) =>
  api.post<UnitScriptResult>(
    '/casegen/integration-test/run',
    data,
    { timeout: 960000 },
  )

/** 清除单个集成测试用例的构建与产物目录。 */
export const clearIntegrationTestCase = (caseDirectory: string) =>
  api.post<UnitScriptResult>(
    '/casegen/integration-test/clear',
    { case_directory: caseDirectory },
    { timeout: 300000 },
  )

/** 解析单个集成测试用例 doc/ 下的 gtest XML 与日志产物。 */
export const getIntegrationTestReport = (caseDirectory: string) =>
  api.get<UnitTestReport>(
    '/casegen/integration-test/report',
    { params: { case_directory: caseDirectory }, timeout: 60000 },
  )

/** 读取集成测试 doc/ 下单个产物文件内容（日志 / XML / Markdown 在线预览）。 */
export const getIntegrationTestArtifactText = (caseDirectory: string, name: string) =>
  api.post<string>(
    '/casegen/integration-test/artifact-text',
    { case_directory: caseDirectory, name },
    { timeout: 30000, responseType: 'text' },
  )

/** 生成集成测试报告：解析集成测试 CASE_BEGIN 用例表并关联 gtest 结果。 */
export const buildIntegrationTestReport = (data: IntegrationReportRequest) =>
  api.post<IntegrationReport>(
    '/casegen/integration-report/build',
    data,
    { timeout: 120000 },
  )

/** 导出集成测试报告 Excel（按软件集成测试报告模板 V2.1 填写）。 */
export const exportIntegrationTestReport = (data: IntegrationReportRequest) =>
  api.post<Blob>(
    '/casegen/integration-report/export',
    data,
    { timeout: 300000, responseType: 'blob' },
  )
