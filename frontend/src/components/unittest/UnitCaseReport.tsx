/**
 * 单元测试用例报告可视化。
 *
 * 展示 doc/ 下的 gtest 执行结果与全部产物；单元测试额外展示 lcov 覆盖率与
 * UNCOVERED_REPORT.md，集成测试可通过 showCoverage / showUncovered 关闭。
 */
import { useState } from 'react'
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Modal,
  Progress,
  Row,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd'
import {
  FileSearchOutlined,
  FolderOpenOutlined,
} from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import { isAxiosError } from 'axios'
import { getUnitTestArtifactText } from '../../api/casegenApi'
import type {
  UnitArtifactInfo,
  UnitCoverageMetric,
  UnitGtestCase,
  UnitTestReport,
} from '../../types/unitRun'

const { Text } = Typography

type ResultRow = UnitGtestCase & { suite: string; rowKey: string }

const STATUS_META: Record<string, { color: string; text: string }> = {
  passed: { color: 'green', text: '通过' },
  failed: { color: 'red', text: '失败' },
  skipped: { color: 'orange', text: '跳过' },
  unknown: { color: 'default', text: '未知' },
}

const ARTIFACT_KIND_META: Record<UnitArtifactInfo['kind'], { color: string; text: string }> = {
  log: { color: 'blue', text: '日志' },
  xml: { color: 'purple', text: 'gtest XML' },
  text: { color: 'default', text: '文本' },
  coverage: { color: 'cyan', text: 'lcov 数据' },
  markdown: { color: 'gold', text: 'Markdown' },
  html: { color: 'green', text: 'HTML 报告' },
  other: { color: 'default', text: '其他' },
}

const PREVIEWABLE_KINDS = new Set<UnitArtifactInfo['kind']>(['log', 'text', 'xml', 'markdown', 'coverage'])

function formatSize(size: number): string {
  if (!size) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(2)} MB`
}

function formatTime(value: string | null | undefined): string {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN')
}

function metricColor(metric: UnitCoverageMetric): string {
  const pct = metric.pct ?? 0
  if (pct >= 90) return '#52c41a'
  if (pct >= 60) return '#faad14'
  return '#ff4d4f'
}

function coverageCell(metric: UnitCoverageMetric | null | undefined) {
  if (!metric || metric.total === 0) {
    return <Text type="secondary">无数据</Text>
  }
  return (
    <Space size={8}>
      <Progress
        percent={metric.pct ?? 0}
        size="small"
        strokeColor={metricColor(metric)}
        style={{ width: 110, marginBottom: 0 }}
        format={value => `${value}%`}
      />
      <Text type="secondary" style={{ fontSize: 12 }}>
        {metric.hit}/{metric.total}
      </Text>
    </Space>
  )
}

function priorityColor(value: string): string {
  if (value.includes('高')) return 'red'
  if (value.includes('中')) return 'orange'
  if (value.includes('低')) return 'blue'
  return 'default'
}

interface UnitCaseReportProps {
  report: UnitTestReport
  /** 读取 doc/ 产物文本；默认使用单元测试接口，集成测试传入自己的接口 */
  loadArtifact?: (caseDirectory: string, name: string) => Promise<{ data: string }>
  /** 是否展示覆盖率卡片与覆盖率明细标签页（集成测试传 false） */
  showCoverage?: boolean
  /** 是否展示未覆盖报告标签页（集成测试传 false） */
  showUncovered?: boolean
}

export function UnitCaseReport({
  report,
  loadArtifact = getUnitTestArtifactText,
  showCoverage = true,
  showUncovered = true,
}: UnitCaseReportProps) {
  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewName, setPreviewName] = useState('')
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewContent, setPreviewContent] = useState('')

  const results = report.test_results
  const totals = results?.totals
  const coverageSummary = showCoverage ? report.coverage?.summary : undefined
  const coverageFiles = showCoverage ? report.coverage?.files ?? [] : []
  const uncovered = report.uncovered_report

  const openPreview = async (name: string) => {
    setPreviewName(name)
    setPreviewContent('')
    setPreviewOpen(true)
    setPreviewLoading(true)
    try {
      const res = await loadArtifact(report.case_directory, name)
      setPreviewContent(res.data)
    } catch (err) {
      const detail = isAxiosError(err) ? err.response?.data?.detail : ''
      setPreviewContent(`读取产物失败${detail ? `：${detail}` : ''}`)
    } finally {
      setPreviewLoading(false)
    }
  }

  const resultRows: ResultRow[] = []
  results?.suites.forEach(suite => {
    suite.cases.forEach((item, index) => {
      resultRows.push({
        ...item,
        suite: suite.name,
        rowKey: `${suite.name}-${item.classname}-${item.name}-${index}`,
      })
    })
  })

  const resultColumns: ColumnsType<ResultRow> = [
    {
      title: '状态',
      dataIndex: 'status',
      width: 76,
      render: (value: string) => {
        const meta = STATUS_META[value] ?? STATUS_META.unknown
        return <Tag color={meta.color}>{meta.text}</Tag>
      },
    },
    {
      title: '用例名',
      dataIndex: 'name',
      ellipsis: true,
      render: (value: string) => <Text code>{value}</Text>,
    },
    {
      title: '所属套件',
      dataIndex: 'suite',
      width: 200,
      ellipsis: true,
    },
    {
      title: '位置',
      dataIndex: 'file',
      width: 200,
      ellipsis: true,
      render: (value: string, record) => (
        <Text type="secondary" style={{ fontSize: 12 }}>
          {value}{record.line ? `:${record.line}` : ''}
        </Text>
      ),
    },
    {
      title: '耗时',
      dataIndex: 'time_ms',
      width: 80,
      render: (value: number) => `${value} ms`,
    },
    {
      title: '失败信息',
      dataIndex: 'failure_message',
      ellipsis: { showTitle: false },
      render: (value: string) =>
        value ? (
          <Text
            type="danger"
            style={{ fontSize: 12, whiteSpace: 'pre-wrap' }}
            ellipsis={{ tooltip: <div style={{ whiteSpace: 'pre-wrap' }}>{value}</div> }}
          >
            {value}
          </Text>
        ) : (
          <Text type="secondary">-</Text>
        ),
    },
  ]

  const coverageColumns: ColumnsType<(typeof coverageFiles)[number]> = [
    {
      title: '源文件',
      dataIndex: 'source_file',
      ellipsis: true,
      render: (value: string, record) => (
        <Space direction="vertical" size={0}>
          <Text code>{value}</Text>
          <Text type="secondary" style={{ fontSize: 12 }} ellipsis>
            {record.source_path}
          </Text>
        </Space>
      ),
    },
    {
      title: '行覆盖',
      dataIndex: 'lines',
      width: 240,
      render: (value: UnitCoverageMetric) => coverageCell(value),
    },
    {
      title: '函数覆盖',
      dataIndex: 'functions',
      width: 240,
      render: (value: UnitCoverageMetric) => coverageCell(value),
    },
    {
      title: '分支覆盖',
      dataIndex: 'branches',
      width: 240,
      render: (value: UnitCoverageMetric) => coverageCell(value),
    },
  ]

  const uncoveredColumns: ColumnsType<Record<string, string>> = uncovered.columns.map((column, index) => ({
    title: column,
    dataIndex: column,
    key: `${column}-${index}`,
    ellipsis: true,
    width:
      column.includes('未覆盖代码') ? 260
        : column.includes('未覆盖原因') ? 220
          : column.includes('建议补充') ? 220
            : column === '序号' ? 64
              : undefined,
    render: (value: string) => {
      if (!value) return <Text type="secondary">-</Text>
      if (column.includes('优先级')) return <Tag color={priorityColor(value)}>{value}</Tag>
      return (
        <Text style={{ fontSize: 12, whiteSpace: 'pre-wrap' }} ellipsis={{ tooltip: value }}>
          {value}
        </Text>
      )
    },
  }))

  const artifactColumns: ColumnsType<UnitArtifactInfo> = [
    {
      title: '产物文件',
      dataIndex: 'name',
      ellipsis: true,
      render: (value: string) => <Text code>{value}</Text>,
    },
    {
      title: '类型',
      dataIndex: 'kind',
      width: 110,
      render: (value: UnitArtifactInfo['kind']) => {
        const meta = ARTIFACT_KIND_META[value] ?? ARTIFACT_KIND_META.other
        return <Tag color={meta.color}>{meta.text}</Tag>
      },
    },
    {
      title: '大小',
      dataIndex: 'size',
      width: 100,
      render: (value: number) => formatSize(value),
    },
    {
      title: '生成时间',
      dataIndex: 'modified_at',
      width: 170,
      render: (value: string | null) => formatTime(value),
    },
    {
      title: '操作',
      key: 'actions',
      width: 170,
      render: (_value, record) => (
        <Space size={4}>
          {PREVIEWABLE_KINDS.has(record.kind) ? (
            <Button type="link" size="small" onClick={() => openPreview(record.name)}>
              预览
            </Button>
          ) : null}
          {record.url ? (
            <Button
              type="link"
              size="small"
              icon={record.kind === 'html' ? <FolderOpenOutlined /> : undefined}
              onClick={() => window.open(record.url as string, '_blank')}
            >
              {record.kind === 'html' ? '打开报告' : '打开'}
            </Button>
          ) : null}
        </Space>
      ),
    },
  ]

  const coverageTab = (
    <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
      {report.coverage?.summary_text ? (
        <Card size="small" title="lcov summary">
          <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
            {report.coverage.summary_text}
          </pre>
        </Card>
      ) : null}
      {coverageFiles.length ? (
        <Table
          rowKey="source_path"
          size="small"
          columns={coverageColumns}
          dataSource={coverageFiles}
          pagination={false}
          expandable={{
            expandedRowRender: record => (
              <Table
                rowKey={item => `${record.source_path}-${item.name}`}
                size="small"
                pagination={false}
                dataSource={record.function_details}
                columns={[
                  {
                    title: '函数',
                    dataIndex: 'name',
                    ellipsis: true,
                    render: (value: string) => <Text code style={{ fontSize: 12 }}>{value}</Text>,
                  },
                  { title: '声明行', dataIndex: 'line', width: 90 },
                  { title: '调用次数', dataIndex: 'calls', width: 100 },
                  {
                    title: '覆盖',
                    dataIndex: 'covered',
                    width: 90,
                    render: (value: boolean) =>
                      value ? <Tag color="green">已覆盖</Tag> : <Tag color="red">未覆盖</Tag>,
                  },
                ]}
              />
            ),
          }}
        />
      ) : (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无覆盖率明细（运行 run.sh 后生成）" />
      )}
    </Space>
  )

  const uncoveredTab = uncovered.exists ? (
    uncovered.rows.length ? (
      <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
        <Text type="secondary" style={{ fontSize: 12 }}>
          来源：{uncovered.path}（{uncovered.count} 条，生成于 {formatTime(uncovered.modified_at)}）
        </Text>
        <Table
          rowKey={(_record, index) => String(index)}
          size="small"
          columns={uncoveredColumns}
          dataSource={uncovered.rows}
          pagination={{ pageSize: 10, size: 'small' }}
          scroll={{ x: 'max-content' }}
        />
      </Space>
    ) : (
      <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
        <Alert
          type="warning"
          showIcon
          message="未解析到固定格式表格"
          description="报告中未找到包含「序号」列的 Markdown 表格，下方为原始内容。"
        />
        <pre style={{ margin: 0, maxHeight: 420, overflow: 'auto', fontSize: 12, whiteSpace: 'pre-wrap' }}>
          {uncovered.text}
        </pre>
      </Space>
    )
  ) : (
    <Empty
      image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={
        <>
          <div>尚未生成未覆盖报告</div>
          <div style={{ fontSize: 12 }}>AI 完成覆盖率分析后会写入 doc/UNCOVERED_REPORT.md</div>
        </>
      }
    />
  )

  return (
    <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
      <Row gutter={[12, 12]}>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="用例总数" value={totals?.tests ?? 0} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="通过" value={totals?.passed ?? 0} valueStyle={{ color: '#52c41a' }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="失败" value={totals?.failed ?? 0} valueStyle={{ color: (totals?.failed ?? 0) ? '#ff4d4f' : undefined }} />
          </Card>
        </Col>
        <Col xs={12} sm={6}>
          <Card size="small">
            <Statistic title="跳过" value={totals?.skipped ?? 0} />
          </Card>
        </Col>
      </Row>

      {coverageSummary ? (
        <Card size="small" title="覆盖率">
          <Row gutter={[16, 12]}>
            {([
              ['行覆盖', coverageSummary.lines],
              ['函数覆盖', coverageSummary.functions],
              ['分支覆盖', coverageSummary.branches],
            ] as [string, UnitCoverageMetric][]).map(([title, metric]) => (
              <Col xs={24} md={8} key={title}>
                <Space direction="vertical" size={2} style={{ display: 'flex' }}>
                  <Space size={8}>
                    <Text strong>{title}</Text>
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      {metric.hit}/{metric.total}
                    </Text>
                  </Space>
                  <Progress
                    percent={metric.pct ?? 0}
                    strokeColor={metricColor(metric)}
                    format={value => `${value}%`}
                  />
                </Space>
              </Col>
            ))}
          </Row>
        </Card>
      ) : null}

      <Tabs
        size="small"
        items={[
          {
            key: 'results',
            label: `用例结果 (${totals?.tests ?? 0})`,
            children: resultRows.length ? (
              <Table
                rowKey="rowKey"
                size="small"
                columns={resultColumns}
                dataSource={resultRows}
                pagination={{ pageSize: 20, size: 'small' }}
              />
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={
                  results
                    ? 'gtest 已执行，但没有发现用例（test_*.cpp 尚未补充用例代码）'
                    : '暂无 gtest 执行结果（运行 run.sh 后生成 doc/test_results.xml）'
                }
              />
            ),
          },
          ...(showCoverage
            ? [{
                key: 'coverage',
                label: `覆盖率明细 (${coverageFiles.length})`,
                children: coverageTab,
              }]
            : []),
          ...(showUncovered
            ? [{
                key: 'uncovered',
                label: `未覆盖报告 (${uncovered.count})`,
                children: uncoveredTab,
              }]
            : []),
          {
            key: 'artifacts',
            label: `产物与日志 (${report.artifacts.length})`,
            children: (
              <Table
                rowKey="relative_path"
                size="small"
                columns={artifactColumns}
                dataSource={report.artifacts}
                pagination={false}
              />
            ),
          },
        ]}
      />

      <Modal
        title={<Space><FileSearchOutlined /><span>{previewName}</span></Space>}
        open={previewOpen}
        onCancel={() => setPreviewOpen(false)}
        footer={null}
        width={920}
        destroyOnClose
      >
        {previewLoading ? (
          <div style={{ padding: '40px 0' }}>
            <Space>
              <span>正在读取产物…</span>
            </Space>
          </div>
        ) : (
          <pre
            style={{
              margin: 0,
              maxHeight: '60vh',
              overflow: 'auto',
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
            {previewContent || '（空文件）'}
          </pre>
        )}
      </Modal>
    </Space>
  )
}
