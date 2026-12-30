/**
 * 集成测试报告。
 *
 * 输入集成测试目录后解析 test_*.cpp 中的 CASE_BEGIN 注释块，结合
 * doc/test_results.xml 的实际执行结果生成报告，并按《软件集成测试
 * 用例模板》导出 Excel。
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
} from '@ant-design/icons'
import { isAxiosError } from 'axios'
import dayjs, { type Dayjs } from 'dayjs'
import {
  buildIntegrationTestReport,
  exportIntegrationTestReport,
} from '../../api/integrationApi'
import { useStore } from '../../stores/useStore'
import { loadStoredWorkspace } from '../../utils/workspaceStorage'
import type {
  IntegrationReport,
  IntegrationReportRow,
} from '../../types/integrationReport'

const { Text, Title } = Typography

const DIRECTORY_KEY = 'integrationreport.directory'
const RUN_DIRECTORY_KEY = 'integrationrun.testDirectory'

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

const columns: ColumnsType<IntegrationReportRow> = [
  {
    title: 'Test Class',
    dataIndex: 'suite',
    width: 150,
    fixed: 'left',
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test API',
    dataIndex: 'api',
    width: 160,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Case ID',
    dataIndex: 'case_id',
    width: 130,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Case',
    dataIndex: 'case_name',
    width: 220,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Case Types',
    dataIndex: 'case_type',
    width: 110,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test method',
    dataIndex: 'test_method',
    width: 110,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test case design method',
    dataIndex: 'design_method',
    width: 160,
    ellipsis: { showTitle: true },
  },
  {
    title: 'precondition',
    dataIndex: 'precondition',
    width: 200,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Procedure',
    dataIndex: 'procedure',
    width: 260,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Expect Result',
    dataIndex: 'expected_result',
    width: 240,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Actual Result',
    dataIndex: 'actual_result',
    width: 240,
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
    title: 'Automation',
    dataIndex: 'automation',
    width: 100,
    ellipsis: { showTitle: true },
  },
  {
    title: 'Test Module',
    dataIndex: 'module',
    width: 150,
    ellipsis: { showTitle: true },
  },
]

const CONCLUSION_FILTERS = ['Pass', 'Fail', 'Skip', 'Not Run']

function rowMatches(row: IntegrationReportRow, keyword: string, conclusion: string): boolean {
  if (conclusion !== 'all' && row.conclusion !== conclusion) return false
  if (!keyword) return true
  const haystack = [
    row.suite, row.api, row.case_id, row.case_name, row.case_type,
    row.test_method, row.design_method, row.precondition, row.procedure,
    row.expected_result, row.actual_result, row.conclusion, row.automation,
    row.module, row.source_file,
  ].join('\n').toLowerCase()
  return haystack.includes(keyword)
}

export default function IntegrationTestReportPage() {
  const workspace = useStore(state => state.workspace)
  const [directory, setDirectory] = useState('')
  const [tester, setTester] = useState('')
  const [softwareVersion, setSoftwareVersion] = useState('')
  const [testDate, setTestDate] = useState('')
  const [report, setReport] = useState<IntegrationReport | null>(null)
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')
  const [keyword, setKeyword] = useState('')
  const [conclusionFilter, setConclusionFilter] = useState('all')

  const executeBuild = async (
    targetDirectory: string,
    targetTester: string,
    targetDate: string,
    targetVersion: string,
  ) => {
    const dir = targetDirectory.trim()
    if (!dir) {
      message.warning('请先填写集成测试目录')
      return
    }
    setDirectory(dir)
    setLoading(true)
    setError('')
    try {
      const res = await buildIntegrationTestReport({
        directory: dir,
        tester: targetTester,
        test_date: targetDate,
        software_version: targetVersion,
      })
      setReport(res.data)
      writeStorage(DIRECTORY_KEY, res.data.directory)
    } catch (err) {
      setReport(null)
      setError(errorText(err, '生成集成测试报告失败'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    const stored = loadStoredWorkspace()
    const storedTester = stored?.tester_name || workspace?.tester_name || ''
    const root = readStorage(DIRECTORY_KEY)
      || readStorage(RUN_DIRECTORY_KEY)
      || stored?.unit_test_root
      || workspace?.unit_test_root
      || ''
    setTester(storedTester)
    if (root) {
      void executeBuild(root, storedTester, '', '')
    }
    // 仅在页面首次挂载时恢复目录与测试人员
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleBuild = () => {
    void executeBuild(directory, tester, testDate, softwareVersion)
  }

  const handleExport = async () => {
    if (!report) return
    setExporting(true)
    try {
      const res = await exportIntegrationTestReport({
        directory: report.directory,
        tester,
        test_date: testDate,
        software_version: softwareVersion,
      })
      const url = URL.createObjectURL(res.data)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `集成测试报告_${dayjs().format('YYYYMMDD_HHmm')}.xlsx`
      anchor.click()
      URL.revokeObjectURL(url)
      message.success('已导出 Excel 报告')
    } catch (err) {
      message.error(errorText(err, '导出集成测试报告失败'))
    } finally {
      setExporting(false)
    }
  }

  const normalizedKeyword = keyword.trim().toLowerCase()

  const visibleRows = useMemo(() => {
    if (!report) return []
    return report.rows.filter(row => rowMatches(row, normalizedKeyword, conclusionFilter))
  }, [report, normalizedKeyword, conclusionFilter])

  return (
    <Space direction="vertical" size={16} style={{ display: 'flex' }}>
      <Card
        title={<><FileSearchOutlined style={{ marginRight: 8 }} />集成测试报告</>}
        extra={(
          <Space wrap>
            <Button
              icon={<DownloadOutlined />}
              disabled={!report}
              loading={exporting}
              onClick={() => void handleExport()}
            >
              导出 Excel
            </Button>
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
              placeholder="集成测试目录，例如 /home/user/integration_tests"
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
              value={softwareVersion}
              placeholder="软件版本"
              onChange={event => setSoftwareVersion(event.target.value)}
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
              placeholder="搜索用例 / 接口 / 结论"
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
        <Text type="secondary" style={{ display: 'block', fontSize: 12, marginTop: 12 }}>
          导出使用《软件集成测试报告模板 V2.1》，按 Test Module 汇总到「1-Test Summary」，
          用例明细写入「2.1-Test Results」。
        </Text>
      </Card>

      {error ? (
        <Alert type="error" showIcon message="生成报告失败" description={error} />
      ) : null}

      {report ? (
        <Card size="small">
          <Space size={[20, 8]} wrap>
            <Title level={5} style={{ margin: 0 }}>{report.directory}</Title>
            <Tag>源文件 {report.totals.files}</Tag>
            <Tag>用例 {report.totals.cases}</Tag>
            <Tag color="green">通过 {report.totals.passed}</Tag>
            <Tag color="red">失败 {report.totals.failed}</Tag>
            <Tag color="orange">跳过 {report.totals.skipped}</Tag>
            <Tag>未执行 {report.totals.not_run}</Tag>
            <Text type="secondary">测试人员：{report.tester || '-'}</Text>
            <Text type="secondary">软件版本：{report.software_version || '-'}</Text>
            <Text type="secondary">测试日期：{report.test_date || '-'}</Text>
            <Text type="secondary">生成时间：{formatTime(report.generated_at)}</Text>
            {(keyword || conclusionFilter !== 'all') ? (
              <Tag color="blue">筛选结果 {visibleRows.length}</Tag>
            ) : null}
          </Space>
        </Card>
      ) : null}

      {report ? (
        <Space direction="vertical" size={12} style={{ display: 'flex' }}>
          {report.files.map(file => {
            const rows = file.rows.filter(row => rowMatches(row, normalizedKeyword, conclusionFilter))
            return (
              <Card
                key={file.directory}
                size="small"
                title={(
                  <Space size={8} wrap>
                    <Text strong>{file.test_file}</Text>
                    <Tag color="green">通过 {file.totals.passed}</Tag>
                    {file.totals.failed > 0 ? <Tag color="red">失败 {file.totals.failed}</Tag> : null}
                    {file.totals.skipped > 0 ? <Tag color="orange">跳过 {file.totals.skipped}</Tag> : null}
                    {file.totals.not_run > 0 ? <Tag>未执行 {file.totals.not_run}</Tag> : null}
                    {file.coverage ? (
                      <Text type="secondary" style={{ fontSize: 12 }}>
                        行 {file.coverage.lines.pct ?? '-'}% · 函数 {file.coverage.functions.pct ?? '-'}% · 分支 {file.coverage.branches.pct ?? '-'}%
                      </Text>
                    ) : null}
                    {(keyword || conclusionFilter !== 'all') ? (
                      <Tag color="blue">筛选后 {rows.length} / {file.rows.length}</Tag>
                    ) : null}
                  </Space>
                )}
                extra={(
                  <Tooltip title={file.directory}>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {file.has_report
                        ? `报告生成：${formatTime(file.report_generated_at)}`
                        : '尚未生成报告'}
                    </Text>
                  </Tooltip>
                )}
              >
                {file.warning ? (
                  <Alert style={{ marginBottom: 8 }} type="warning" showIcon message={file.warning} />
                ) : null}
                {!file.has_report && file.rows.length > 0 ? (
                  <Alert
                    style={{ marginBottom: 8 }}
                    type="info"
                    showIcon
                    message="该测试文件尚未生成 gtest 报告，实际结果与判定结论显示为「Not Run」"
                  />
                ) : null}
                <Table<IntegrationReportRow>
                  size="small"
                  bordered
                  rowKey={(row, index) => `${row.case_id}-${row.source_line ?? 0}-${index}`}
                  columns={columns}
                  dataSource={rows}
                  scroll={{ x: 2200 }}
                  pagination={rows.length > 10 ? { pageSize: 10, showSizeChanger: false } : false}
                  locale={{ emptyText: '暂无匹配用例' }}
                />
              </Card>
            )
          })}
        </Space>
      ) : !error && !loading ? (
        <Card>
          <Empty description="填写集成测试目录后生成集成测试报告" />
        </Card>
      ) : null}
    </Space>
  )
}
