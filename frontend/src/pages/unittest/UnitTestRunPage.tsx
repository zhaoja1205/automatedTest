/**
 * 单元测试执行。
 *
 * 输入「单元测试用例 → 生成测试目录」创建的测试目录后：
 * - 识别 类别 / 器件 / 用例 三级 Module 分层；
 * - 每个用例可运行（调用用例目录的 run.sh：build + gtest + coverage）
 *   与清除（调用 Makefile 的 clean / clean-doc）；
 * - 解析并可视化 doc/ 下的 gtest XML、lcov 覆盖率、UNCOVERED_REPORT.md 与日志。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Card,
  Col,
  Drawer,
  Empty,
  Input,
  Modal,
  Row,
  Space,
  Tag,
  Typography,
  message,
} from 'antd'
import {
  ApartmentOutlined,
  FolderOpenOutlined,
  PlayCircleOutlined,
  ScanOutlined,
  SolutionOutlined,
} from '@ant-design/icons'
import { isAxiosError } from 'axios'
import {
  clearUnitTestCase,
  getUnitTestReport,
  runUnitTestCase,
  scanUnitTestTree,
} from '../../api/casegenApi'
import {
  UnitCaseTree,
  UnitCaseTreeEmpty,
  flattenCases,
  hasNoTestCases,
} from '../../components/unittest/UnitCaseTree'
import { UnitCaseDetail } from '../../components/unittest/UnitCaseDetail'
import { loadStoredWorkspace } from '../../utils/workspaceStorage'
import type {
  UnitScriptResult,
  UnitTestCaseInfo,
  UnitTestReport,
  UnitTestTree,
} from '../../types/unitRun'

const { Text, Title } = Typography

const DIRECTORY_KEY = 'unitrun.testDirectory'
const EXTRA_INCLUDES_KEY = 'unitrun.extraIncludes'
const EXTRA_DEFINES_KEY = 'unitrun.extraDefines'

function readStorage(key: string): string {
  try {
    return localStorage.getItem(key) ?? ''
  } catch {
    return ''
  }
}

function writeStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    // 忽略存储失败
  }
}

function formatTime(value: string | null | undefined): string {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN')
}

function errorText(err: unknown, fallback: string): string {
  if (isAxiosError(err)) {
    const detail = err.response?.data?.detail
    if (typeof detail === 'string' && detail) return detail
  }
  if (err instanceof Error && err.message) return err.message
  return fallback
}

export default function UnitTestRunPage() {
  const [directory, setDirectory] = useState(() => readStorage(DIRECTORY_KEY))
  const [tree, setTree] = useState<UnitTestTree | null>(null)
  const [scanning, setScanning] = useState(false)
  const [scanError, setScanError] = useState('')
  const [selectedDirectory, setSelectedDirectory] = useState<string | null>(null)
  const [report, setReport] = useState<UnitTestReport | null>(null)
  const [reportLoading, setReportLoading] = useState(false)
  const [runningDirectory, setRunningDirectory] = useState<string | null>(null)
  const [clearingDirectory, setClearingDirectory] = useState<string | null>(null)
  const [extraIncludes, setExtraIncludes] = useState(() => readStorage(EXTRA_INCLUDES_KEY))
  const [extraDefines, setExtraDefines] = useState(() => readStorage(EXTRA_DEFINES_KEY))
  const [scriptResult, setScriptResult] = useState<UnitScriptResult | null>(null)
  const [scriptAction, setScriptAction] = useState<'run' | 'clear'>('run')
  const [logOpen, setLogOpen] = useState(false)
  // 报告请求序号：快速切换用例时丢弃过期响应
  const reportRequestRef = useRef(0)

  const allCases = useMemo(() => flattenCases(tree), [tree])
  const selectedCase = useMemo(
    () => allCases.find(item => item.directory === selectedDirectory) ?? null,
    [allCases, selectedDirectory],
  )

  const loadReport = useCallback(async (caseDirectory: string) => {
    const requestId = reportRequestRef.current + 1
    reportRequestRef.current = requestId
    setReportLoading(true)
    try {
      const res = await getUnitTestReport(caseDirectory)
      if (reportRequestRef.current === requestId) {
        setReport(res.data)
      }
    } catch (err) {
      if (reportRequestRef.current === requestId) {
        setReport(null)
        message.error(errorText(err, '读取单元测试报告失败'))
      }
    } finally {
      if (reportRequestRef.current === requestId) {
        setReportLoading(false)
      }
    }
  }, [])

  /** 只刷新用例树（运行 / 清除后更新状态与统计），保持当前选中用例。 */
  const refreshTreeOnly = useCallback(async () => {
    if (!tree) return
    try {
      const res = await scanUnitTestTree(tree.directory)
      setTree(res.data)
    } catch {
      // 刷新失败不影响已展示的报告
    }
  }, [tree])

  const handleSelect = useCallback((caseInfo: UnitTestCaseInfo) => {
    setSelectedDirectory(caseInfo.directory)
    setReport(null)
    setScriptResult(null)
    void loadReport(caseInfo.directory)
  }, [loadReport])

  const runScan = useCallback(async (rawDirectory: string, keepSelection: boolean) => {
    const trimmed = rawDirectory.trim()
    if (!trimmed) {
      message.warning('请输入测试目录')
      return
    }
    setScanning(true)
    setScanError('')
    try {
      const res = await scanUnitTestTree(trimmed)
      const data = res.data
      setTree(data)
      setDirectory(data.directory)
      writeStorage(DIRECTORY_KEY, data.directory)

      const cases = flattenCases(data)
      const preferred = (keepSelection
        ? cases.find(item => item.directory === selectedDirectory)
        : undefined)
        ?? cases.find(item => item.summary.has_report)
        ?? cases[0]

      if (preferred) {
        setSelectedDirectory(preferred.directory)
        setReport(null)
        setScriptResult(null)
        await loadReport(preferred.directory)
      } else {
        setSelectedDirectory(null)
        setReport(null)
        setScriptResult(null)
      }
      message.success(
        `已识别 ${data.totals.case_count} 个用例，${data.totals.report_count} 个已有报告`,
      )
    } catch (err) {
      setTree(null)
      setSelectedDirectory(null)
      setReport(null)
      setScriptResult(null)
      setScanError(errorText(err, '扫描测试目录失败'))
    } finally {
      setScanning(false)
    }
  }, [loadReport, selectedDirectory])

  // 首次进入时自动扫描上次使用的测试目录；没有记录时使用工作区配置的默认目录
  useEffect(() => {
    const saved = readStorage(DIRECTORY_KEY) || loadStoredWorkspace()?.unit_test_root || ''
    if (saved) {
      setDirectory(saved)
      void runScan(saved, false)
    }
    // 仅在页面首次挂载时执行
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  /**
   * 运行入口：用例代码为空占位时先弹确认框，避免用户误以为跑过了用例。
   */
  const requestRun = (target: UnitTestCaseInfo) => {
    if (runningDirectory || clearingDirectory) {
      message.warning('请等待当前用例执行 / 清除结束')
      return
    }
    if (!hasNoTestCases(target)) {
      void handleRun(target)
      return
    }
    const emptyNames = (target.test_files ?? []).map(file => file.name)
    Modal.confirm({
      title: '用例代码仍为空',
      content: (
        <div>
          <p>
            当前用例的 {emptyNames.length > 0 ? '用例文件' : '测试代码'} 还是空占位，
            运行只会完成编译链路与工具链自检，不会执行任何测试断言。
          </p>
          {emptyNames.length > 0 ? (
            <p>
              空文件：
              {emptyNames.map(name => (
                <Tag key={name} color="gold">
                  {name}
                </Tag>
              ))}
            </p>
          ) : null}
          <p>建议先在「单元测试用例」页面生成并补全用例，再回来运行。</p>
        </div>
      ),
      okText: '仍要运行',
      cancelText: '取消',
      onOk: () => {
        void handleRun(target)
      },
    })
  }

  const handleRun = async (target: UnitTestCaseInfo) => {
    if (runningDirectory || clearingDirectory) {
      message.warning('请等待当前用例执行 / 清除结束')
      return
    }
    if (selectedDirectory !== target.directory) {
      setSelectedDirectory(target.directory)
      setReport(null)
    }
    setRunningDirectory(target.directory)
    setScriptResult(null)
    try {
      const res = await runUnitTestCase({
        case_directory: target.directory,
        extra_includes: extraIncludes.trim(),
        extra_defines: extraDefines.trim(),
      })
      writeStorage(EXTRA_INCLUDES_KEY, extraIncludes)
      writeStorage(EXTRA_DEFINES_KEY, extraDefines)
      setScriptResult(res.data)
      setScriptAction('run')
      setReport(res.data.report)
      if (res.data.success) {
        message.success(`运行完成，用时 ${(res.data.duration_ms / 1000).toFixed(1)} 秒`)
      } else {
        message.error(`运行失败（退出码 ${res.data.exit_code}）`)
        setLogOpen(true)
      }
      await refreshTreeOnly()
    } catch (err) {
      message.error(errorText(err, '运行单元测试用例失败'))
    } finally {
      setRunningDirectory(null)
    }
  }

  const handleClear = async (target: UnitTestCaseInfo) => {
    if (runningDirectory || clearingDirectory) {
      message.warning('请等待当前用例执行 / 清除结束')
      return
    }
    if (selectedDirectory !== target.directory) {
      setSelectedDirectory(target.directory)
      setReport(null)
    }
    setClearingDirectory(target.directory)
    try {
      const res = await clearUnitTestCase(target.directory)
      setScriptResult(res.data)
      setScriptAction('clear')
      setReport(res.data.report)
      if (res.data.success) {
        message.success('已清除 build/ 与 doc/ 产物')
      } else {
        message.warning('清除完成，但脚本返回非零退出码，请查看清除日志')
        setLogOpen(true)
      }
      await refreshTreeOnly()
    } catch (err) {
      message.error(errorText(err, '清除单元测试产物失败'))
    } finally {
      setClearingDirectory(null)
    }
  }

  const handleRefreshReport = async () => {
    if (!selectedCase) return
    await loadReport(selectedCase.directory)
    await refreshTreeOnly()
  }

  const totals = tree?.totals

  return (
    <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
      <Card>
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <Space wrap>
            <PlayCircleOutlined style={{ color: '#2f54eb', fontSize: 20 }} />
            <Title level={4} style={{ margin: 0 }}>单元测试执行</Title>
            {totals ? <Tag color="blue">{totals.case_count} 个用例</Tag> : null}
            {totals && totals.tests ? <Tag color="green">通过 {totals.passed}</Tag> : null}
            {totals?.failed ? <Tag color="red">失败 {totals.failed}</Tag> : null}
            {totals?.uncovered ? <Tag color="orange">未覆盖 {totals.uncovered}</Tag> : null}
          </Space>
          {scriptResult ? (
            <Button icon={<SolutionOutlined />} onClick={() => setLogOpen(true)}>
              查看上次{scriptAction === 'run' ? '运行' : '清除'}日志
            </Button>
          ) : null}
        </div>

        <Space.Compact style={{ display: 'flex', width: '100%', maxWidth: 820, marginTop: 12 }}>
          <Input
            value={directory}
            prefix={<FolderOpenOutlined />}
            placeholder="/home/tstj/桌面/test"
            allowClear
            onChange={event => setDirectory(event.target.value)}
            onPressEnter={() => void runScan(directory, true)}
          />
          <Button
            type="primary"
            icon={<ScanOutlined />}
            loading={scanning}
            onClick={() => void runScan(directory, true)}
          >
            扫描目录
          </Button>
        </Space.Compact>
        <Text type="secondary" style={{ display: 'block', fontSize: 12, marginTop: 8 }}>
          测试目录由「单元测试用例 → 生成测试目录」创建，结构为 类别 / 器件 / 用例；
          每个用例目录内包含 run.sh、Makefile、mirror、test_*.cpp 与 doc/。
        </Text>

        {scanError ? (
          <Alert style={{ marginTop: 12 }} type="error" showIcon message={scanError} />
        ) : null}
      </Card>

      {tree ? (
        <Row gutter={[16, 16]}>
          <Col xs={24} lg={9} xl={8}>
            <Card
              size="small"
              title={<Space><ApartmentOutlined /><span>Module 分层与用例</span></Space>}
              extra={
                <Text type="secondary" style={{ fontSize: 12 }}>
                  更新于 {formatTime(tree.scanned_at)}
                </Text>
              }
              styles={{ body: { maxHeight: 'calc(100vh - 330px)', overflowY: 'auto' } }}
            >
              <UnitCaseTree
                tree={tree}
                selectedDirectory={selectedDirectory}
                runningDirectory={runningDirectory}
                clearingDirectory={clearingDirectory}
                onSelect={handleSelect}
                onRun={caseInfo => requestRun(caseInfo)}
                onClear={caseInfo => void handleClear(caseInfo)}
              />
            </Card>
          </Col>
          <Col xs={24} lg={15} xl={16}>
            <Card size="small">
              {selectedCase ? (
                <UnitCaseDetail
                  caseInfo={selectedCase}
                  report={report}
                  reportLoading={reportLoading}
                  runLoading={runningDirectory === selectedCase.directory}
                  clearLoading={clearingDirectory === selectedCase.directory}
                  extraIncludes={extraIncludes}
                  extraDefines={extraDefines}
                  onExtraIncludesChange={setExtraIncludes}
                  onExtraDefinesChange={setExtraDefines}
                  onRun={() => requestRun(selectedCase)}
                  onClear={() => void handleClear(selectedCase)}
                  onRefreshReport={() => void handleRefreshReport()}
                />
              ) : (
                <Empty description="请从左侧选择一个用例" />
              )}
            </Card>
          </Col>
        </Row>
      ) : (
        <Card size="small">
          <UnitCaseTreeEmpty />
        </Card>
      )}

      <Drawer
        title={
          <Space wrap>
            <span>{scriptAction === 'run' ? '运行日志' : '清除日志'}</span>
            {scriptResult ? (
              <Tag color={scriptResult.success ? 'green' : 'red'}>
                {scriptResult.success ? '成功' : '失败'}
              </Tag>
            ) : null}
            {scriptResult?.timed_out ? <Tag color="orange">超时终止</Tag> : null}
          </Space>
        }
        open={logOpen}
        onClose={() => setLogOpen(false)}
        width={920}
        destroyOnClose
      >
        {scriptResult ? (
          <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              退出码 {scriptResult.exit_code}，耗时 {(scriptResult.duration_ms / 1000).toFixed(1)} 秒
              {scriptResult.removed?.length ? `，已清除：${scriptResult.removed.join('、')}` : ''}
            </Text>
            <pre
              style={{
                margin: 0,
                fontSize: 12,
                lineHeight: 1.55,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                background: '#fafafa',
                border: '1px solid #f0f0f0',
                borderRadius: 6,
                padding: 12,
              }}
            >
              {scriptResult.log || '（无输出）'}
            </pre>
          </Space>
        ) : (
          <Empty description="暂无执行日志" />
        )}
      </Drawer>
    </Space>
  )
}
