/**
 * 集成测试模块 API。
 *
 * 集成测试不划分 Module：扫描源码、勾选文件后，把所有所选源文件
 * 生成到一个集成测试目录；执行阶段调用独立的 /integration-test 接口。
 */
import api from './axios'
import type {
  IntegrationTestScaffoldResult,
  SourceScanResult,
} from '../types/casegen'
import type {
  UnitScriptResult,
  UnitTestReport,
  UnitTestTree,
} from '../types/unitRun'

/** 扫描集成测试被测源码目录 */
export const scanIntegrationSourceDirectory = (path: string) =>
  api.post<SourceScanResult>(
    '/casegen/integration-test/source-scan',
    { path },
    { timeout: 60000 },
  )

/**
 * 把所选源文件作为一个集成测试套件，生成到指定测试目录。
 * mirror 保留源文件相对路径，并包含同主文件名头文件。
 */
export const generateIntegrationTestScaffold = (data: {
  source_directory: string
  test_directory: string
  files: string[]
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

/** 运行单个集成测试用例：执行 run.sh（build + gtest + coverage）。 */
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

/** 解析单个集成测试用例 doc/ 下的 gtest XML 与覆盖率数据。 */
export const getIntegrationTestReport = (caseDirectory: string) =>
  api.get<UnitTestReport>(
    '/casegen/integration-test/report',
    { params: { case_directory: caseDirectory }, timeout: 60000 },
  )
