/**
 * 单元测试报告。
 *
 * 输入测试目录后解析 test_*.cpp 中的 CASE_BEGIN 注释块，并按源文件分别
 * 生成用例表；实际输出 / 判定结论来自用例 doc/test_results.xml，测试
 * 人员与默认测试环境来自「工作区配置 → 单元测试配置」。
 */
import { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  Empty,
  Input,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import {
  DownloadOutlined,
  FileSearchOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
  SettingOutlined,
} from '@ant-design/icons'
import { isAxiosError } from 'axios'
import dayjs, { type Dayjs } from 'dayjs'
import { useNavigate } from 'react-router-dom'
import {
  buildUnitTestReport,
  exportUncoveredReport,
  exportUnitTestArtifacts,
  exportUnitTestReport,
} from '../../api/casegenApi'
import { useStore } from '../../stores/useStore'
import { loadStoredWorkspace } from '../../utils/workspaceStorage'
import type {
  UnitReport,
  UnitReportFile,
  UnitReportRow,
} from '../../types/unitReport'

const { Text, Title } = Typography

const DIRECTORY_KEY = 'unitreport.directory'
const RUN_DIRECTORY_KEY = 'unitrun.testDirectory'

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

const CONCLUSION_COLORS: Record<string, string> = {
  Pass: 'green',
  Fail: 'red',
  Skip: 'orange',
  'Not Run': 'default',
}


const columns: ColumnsType<UnitReportRow> = [
  {
    title: 'Case 序号',
    dataIndex: 'case_no',
    width: 84,
    fixed: 'left',
    render: value => <Text strong>{String(value)}</Text>,
  },
  {
    title: '详细设计ID',
    dataIndex: 'design_id',
    width: 110,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Unit',
    dataIndex: 'unit',
    width: 150,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Function',
    dataIndex: 'function',
    width: 150,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Suite',
    dataIndex: 'suite',
    width: 170,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Case',
    dataIndex: 'case_name',
    width: 230,
    ellipsis: { showTitle: true },
  },
  {
    title: '测试用例设计方法',
    dataIndex: 'design_method',
    width: 130,
    ellipsis: { showTitle: true },
  },
  {
    title: '测试方法',
    dataIndex: 'test_method',
    width: 100,
    ellipsis: { showTitle: true },
  },
  {
    title: '测试先决条件',
    dataIndex: 'precondition',
    width: 200,
    ellipsis: { showTitle: true },
  },
  {
    title: '测试环境',
    dataIndex: 'environment',
    width: 140,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Case Type',
    dataIndex: 'case_type',
    width: 90,
  },
  {
    title: 'Priority',
    dataIndex: 'priority',
    width: 74,
    render: value => {
      const text = String(value)
      const color = text === 'P0' ? 'red' : text === 'P1' ? 'orange' : text === 'P2' ? 'blue' : 'default'
      return <Tag color={color}>{text}</Tag>
    },
  },
  {
    title: 'Test Input',
    dataIndex: 'test_input',
    width: 250,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Expected Result',
    dataIndex: 'expected_result',
    width: 260,
    ellipsis: { showTitle: true },
  },
  {
    title: '实际输出',
    dataIndex: 'actual_output',
    width: 260,
    ellipsis: { showTitle: true },
  },
  {
    title: '判定结论',
    dataIndex: 'conclusion',
    width: 88,
    render: value => {
      const text = String(value)
      return <Tag color={CONCLUSION_COLORS[text] || 'default'}>{text}</Tag>
    },
  },
  {
    title: '备注',
    dataIndex: 'remark',
    width: 170,
    ellipsis: { showTitle: true },
  },
  {
    title: '测试人员',
    dataIndex: 'tester',
    width: 100,
    ellipsis: { showTitle: true },
  },
  {
    title: '测试日期',
    dataIndex: 'test_date',
    width: 100,
  },
]

const CONCLUSION_FILTERS = ['Pass', 'Fail', 'Skip', 'Not Run']

function rowMatches(row: UnitReportRow, keyword: string, conclusion: string): boolean {
  if (conclusion !== 'all' && row.conclusion !== conclusion) return false
  if (!keyword) return true
  const haystack = [
    row.case_no, row.design_id, row.unit, row.function, row.suite,
    row.case_name, row.design_method, row.test_method, row.precondition,
    row.environment, row.case_type, row.priority, row.test_input,
    row.expected_result, row.actual_output, row.conclusion, row.remark,
    row.tester, row.test_date,
  ].join('\n').toLowerCase()
  return haystack.includes(keyword)
}

function coverageText(coverage: UnitReportFile['coverage']): string {
  if (!coverage) return ''
  const percent = (metric: { pct: number | null }) =>
    metric.pct === null ? '-' : `${metric.pct}%`
  return `行 ${percent(coverage.lines)} · 函数 ${percent(coverage.functions)} · 分支 ${percent(coverage.branches)}`
}

function fileMatches(file: UnitReportFile, keyword: string): boolean {
  if (!keyword) return true
  return `${file.unit}\n${file.test_file}\n${file.relative_directory}`
    .toLowerCase()
    .includes(keyword)
}

export default function UnitTestReportPage() {
  const navigate = useNavigate()
  const workspace = useStore(state => state.workspace)
  const [directory, setDirectory] = useState('')
  const [tester, setTester] = useState('')
  const [environment, setEnvironment] = useState('')
  const [testDate, setTestDate] = useState('')
  const [report, setReport] = useState<UnitReport | null>(null)
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportingCases, setExportingCases] = useState(false)
  const [exportingUncovered, setExportingUncovered] = useState(false)
  const [exportingArtifacts, setExportingArtifacts] = useState(false)
  const [error, setError] = useState('')
  const [keyword, setKeyword] = useState('')
  const [conclusionFilter, setConclusionFilter] = useState('all')
  const [showEmptyFiles, setShowEmptyFiles] = useState(false)

  const executeBuild = async (
    targetDirectory: string,
    targetTester: string,
    targetDate: string,
    targetEnvironment: string,
  ) => {
    const dir = targetDirectory.trim()
    if (!dir) {
      message.warning('请先填写单元测试目录')
      return
    }
    setDirectory(dir)
    setLoading(true)
    setError('')
    try {
      const res = await buildUnitTestReport({
        directory: dir,
        tester: targetTester,
        test_date: targetDate,
        environment: targetEnvironment,
      })
      setReport(res.data)
      writeStorage(DIRECTORY_KEY, res.data.directory)
    } catch (err) {
      setReport(null)
      setError(errorText(err, '生成单元测试报告失败'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    const stored = loadStoredWorkspace()
    const storedTester = stored?.tester_name || workspace?.tester_name || ''
    const storedEnv = stored?.unit_test_environment || workspace?.unit_test_environment || ''
    const root = readStorage(DIRECTORY_KEY)
      || readStorage(RUN_DIRECTORY_KEY)
      || stored?.unit_test_root
      || workspace?.unit_test_root
      || ''
    setTester(storedTester)
    setEnvironment(storedEnv)
    if (root) {
      void executeBuild(root, storedTester, '', storedEnv)
    }
    // 仅在页面首次挂载时恢复配置
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleBuild = () => {
    void executeBuild(directory, tester, testDate, environment)
  }

  const handleExport = async () => {
    if (!report) return
    setExporting(true)
    try {
      const res = await exportUnitTestReport({
        directory: report.directory,
        tester,
        test_date: testDate,
        environment,
      })
      const url = URL.createObjectURL(res.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `单元测试报告_${dayjs().format('YYYYMMDD_HHmm')}.xlsx`
      anchor.click()
      URL.revokeObjectURL(url)
      message.success('已导出 Excel 报告')
    } catch (err) {
      message.error(errorText(err, '导出单元测试报告失败'))
    } finally {
      setExporting(false)
    }
  }

  const handleExportCases = async () => {
    if (!report) return
    setExportingCases(true)
    try {
      const res = await exportUnitTestReport({
        directory: report.directory,
        tester,
        test_date: testDate,
        environment,
        cases_only: true,
      })
      const url = URL.createObjectURL(res.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `单元测试用例_${dayjs().format('YYYYMMDD_HHmm')}.xlsx`
      anchor.click()
      URL.revokeObjectURL(url)
      message.success('已下载单元测试用例表')
    } catch (err) {
      message.error(errorText(err, '下载单元测试用例表失败'))
    } finally {
      setExportingCases(false)
    }
  }

  const handleExportUncovered = async () => {
    if (!report) return
    setExportingUncovered(true)
    try {
      const res = await exportUncoveredReport({
        directory: report.directory,
        tester,
        test_date: testDate,
        environment,
      })
      const url = URL.createObjectURL(res.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `未覆盖报告_${dayjs().format('YYYYMMDD_HHmm')}.md`
      anchor.click()
      URL.revokeObjectURL(url)
      message.success('已下载未覆盖报告')
    } catch (err) {
      message.error(errorText(err, '下载未覆盖报告失败'))
    } finally {
      setExportingUncovered(false)
    }
  }

  const handleExportArtifacts = async () => {
    if (!report) return
    setExportingArtifacts(true)
    try {
      const res = await exportUnitTestArtifacts({
        directory: report.directory,
        tester,
        test_date: testDate,
        environment,
      })
      const url = URL.createObjectURL(res.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `单元测试产物_${dayjs().format('YYYYMMDD_HHmm')}.zip`
      anchor.click()
      URL.revokeObjectURL(url)
      message.success('已下载产物压缩包')
    } catch (err) {
      message.error(errorText(err, '下载产物压缩包失败'))
    } finally {
      setExportingArtifacts(false)
    }
  }

  const normalizedKeyword = keyword.trim().toLowerCase()

  const visibleFiles = useMemo(() => {
    if (!report) return []
    return report.files
      .filter(file => fileMatches(file, normalizedKeyword))
      .map(file => {
        const rows = file.rows.filter(row => rowMatches(row, normalizedKeyword, conclusionFilter))
        return { file, rows }
      })
      .filter(item => showEmptyFiles || item.rows.length > 0)
  }, [report, normalizedKeyword, conclusionFilter, showEmptyFiles])

  const matchedCount = useMemo(
    () => visibleFiles.reduce((sum, item) => sum + item.rows.length, 0),
    [visibleFiles],
  )

  const emptyFileCount = useMemo(() => {
    if (!report) return 0
    return report.files.filter(file => file.rows.length === 0).length
  }, [report])

  return (
    <Space direction="vertical" size={16} style={{ display: 'flex' }}>
      <Card
        title={<><FileSearchOutlined style={{ marginRight: 8 }} />单元测试报告</>}
        extra={(
          <Space wrap>
            <Button
              icon={<SettingOutlined />}
              onClick={() => navigate('/config/workspace')}
            >
              工作区配置
            </Button>
            <Button
              icon={<DownloadOutlined />}
              disabled={!report}
              loading={exporting}
              onClick={() => void handleExport()}
            >
              导出 Excel
            </Button>
            <Tooltip title="只下载用例表格（不含 Summary results of software、Software Unit Verfication A）">
              <Button
                icon={<DownloadOutlined />}
                disabled={!report}
                loading={exportingCases}
                onClick={() => void handleExportCases()}
              >
                下载用例
              </Button>
            </Tooltip>
            <Tooltip title="整合所有单元的 doc/UNCOVERED_REPORT.md 为一份 Markdown 报告">
              <Button
                icon={<DownloadOutlined />}
                disabled={!report}
                loading={exportingUncovered}
                onClick={() => void handleExportUncovered()}
              >
                下载未覆盖报告
              </Button>
            </Tooltip>
            <Tooltip title="打包下载产物：测试用例文档 + 测试报告文档、coverage HTML 覆盖率文件、未覆盖报告说明文档、测试代码（代码 + Makefile + run.sh + gtest/lcov 工具链）">
              <Button
                icon={<DownloadOutlined />}
                disabled={!report}
                loading={exportingArtifacts}
                onClick={() => void handleExportArtifacts()}
              >
                下载产物
              </Button>
            </Tooltip>
            <Button
              type="primary"
              icon={<ReloadOutlined />}
              loading={loading}
              onClick={handleBuild}
            >
              生成报告
            </Button>
          </Space>
        )}
      >
        <Row gutter={[12, 12]}>
          <Col xs={24} xl={9}>
            <Input
              allowClear
              value={directory}
              prefix={<FolderOpenOutlined />}
              placeholder="单元测试目录，例如 /home/user/test"
              onChange={event => setDirectory(event.target.value)}
              onPressEnter={handleBuild}
            />
          </Col>
          <Col xs={12} sm={8} xl={4}>
            <Input
              value={tester}
              placeholder="测试人员"
              onChange={event => setTester(event.target.value)}
            />
          </Col>
          <Col xs={12} sm={8} xl={4}>
            <Input
              value={environment}
              placeholder="测试环境"
              onChange={event => setEnvironment(event.target.value)}
            />
          </Col>
          <Col xs={12} sm={8} xl={3}>
            <DatePicker
              style={{ width: '100%' }}
              value={testDate ? dayjs(testDate) : null}
              format="YYYY-MM-DD"
              placeholder="默认取报告日期"
              onChange={(value: Dayjs | null) => setTestDate(value ? value.format('YYYY-MM-DD') : '')}
            />
          </Col>
          <Col xs={12} sm={8} xl={4}>
            <Input
              allowClear
              value={keyword}
              placeholder="搜索用例 / 函数 / 结论"
              onChange={event => setKeyword(event.target.value)}
            />
          </Col>
          <Col xs={12} sm={8} xl={3}>
            <Select
              style={{ width: '100%' }}
              value={conclusionFilter}
              onChange={setConclusionFilter}
              options={[
                { value: 'all', label: '全部结论' },
                ...CONCLUSION_FILTERS.map(value => ({ value, label: value })),
              ]}
            />
          </Col>
        </Row>
        <Space size={[16, 8]} wrap style={{ marginTop: 12 }}>
          <Text type="secondary">
            测试人员与默认测试环境可在「配置 → 工作区配置 → 单元测试配置」中设置。
          </Text>
          {emptyFileCount > 0 ? (
            <Space size={6}>
              <Switch size="small" checked={showEmptyFiles} onChange={setShowEmptyFiles} />
              <Text type="secondary">显示无用例文件（{emptyFileCount}）</Text>
            </Space>
          ) : null}
        </Space>
      </Card>

      {error ? (
        <Alert type="error" showIcon message="生成报告失败" description={error} />
      ) : null}

      {report ? (
        <>
          <Card size="small">
            <Space size={[20, 8]} wrap>
              <Title level={5} style={{ margin: 0 }}>{report.directory}</Title>
              <Tag>源文件 {report.totals.files}</Tag>
              {emptyFileCount > 0 ? (
                <Text type="secondary">其中 {emptyFileCount} 个为空用例文件</Text>
              ) : null}
              <Tag>用例 {report.totals.cases}</Tag>
              <Tag color="green">通过 {report.totals.passed}</Tag>
              <Tag color="red">失败 {report.totals.failed}</Tag>
              <Tag color="orange">跳过 {report.totals.skipped}</Tag>
              <Tag>未执行 {report.totals.not_run}</Tag>
              <Text type="secondary">测试人员：{report.tester || '-'}</Text>
              <Text type="secondary">
                测试日期：{testDate || '按 gtest 报告日期'}
              </Text>
              <Text type="secondary">生成时间：{formatTime(report.generated_at)}</Text>
              {(keyword || conclusionFilter !== 'all') ? (
                <Tag color="blue">筛选结果 {matchedCount}</Tag>
              ) : null}
            </Space>
          </Card>

          {visibleFiles.length === 0 ? (
            <Card>
              <Empty description="没有符合筛选条件的用例" />
            </Card>
          ) : null}

          {visibleFiles.map(({ file, rows }) => (
            <Card
              key={`${file.directory}/${file.test_file}`}
              size="small"
              title={(
                <Space size={8} wrap>
                  <Text strong>{file.unit}</Text>
                  <Text type="secondary" style={{ fontSize: 12 }}>{file.test_file}</Text>
                  <Tag color="green">通过 {file.totals.passed}</Tag>
                  {file.totals.failed > 0 ? <Tag color="red">失败 {file.totals.failed}</Tag> : null}
                  {file.totals.skipped > 0 ? <Tag color="orange">跳过 {file.totals.skipped}</Tag> : null}
                  {file.totals.not_run > 0 ? <Tag>未执行 {file.totals.not_run}</Tag> : null}
                  {file.coverage ? (
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {coverageText(file.coverage)}
                    </Text>
                  ) : null}
                  {(keyword || conclusionFilter !== 'all') ? (
                    <Tag color="blue">筛选后 {rows.length} / {file.rows.length}</Tag>
                  ) : null}
                </Space>
              )}
              extra={(
                <Tooltip title={file.directory}>
                  <div style={{ textAlign: 'right' }}>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                      {file.relative_directory}
                    </Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {file.has_report
                        ? `报告生成：${formatTime(file.report_generated_at)}`
                        : '尚未生成报告'}
                    </Text>
                  </div>
                </Tooltip>
              )}
            >
              {file.warning ? (
                <Alert
                  style={{ marginBottom: 8 }}
                  type="warning"
                  showIcon
                  message={file.warning}
                />
              ) : null}
              {!file.has_report && file.rows.length > 0 ? (
                <Alert
                  style={{ marginBottom: 8 }}
                  type="info"
                  showIcon
                  message="该源文件尚未生成 gtest 报告，实际输出与判定结论显示为「Not Run」"
                />
              ) : null}
              <Table<UnitReportRow>
                size="small"
                bordered
                rowKey={(row, index) => `${row.case_no}-${row.source_line ?? 0}-${index}`}
                columns={columns}
                dataSource={rows}
                scroll={{ x: 3000 }}
                pagination={rows.length > 10 ? { pageSize: 10, showSizeChanger: false } : false}
                locale={{ emptyText: '暂无匹配用例' }}
              />
            </Card>
          ))}
        </>
      ) : !error && !loading ? (
        <Card>
          <Empty description="填写测试目录后生成单元测试报告" />
        </Card>
      ) : null}
    </Space>
  )
}
