import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  Card,
  Table,
  Tag,
  Row,
  Col,
  Statistic,
  Button,
  Space,
  Typography,
  Tooltip,
  Spin,
  message,
  Descriptions,
  Select,
} from 'antd'
import {
  ArrowLeftOutlined,
  BarChartOutlined,
  FileTextOutlined,
  PictureOutlined,
} from '@ant-design/icons'
import { getRunDetail } from '../api/historyApi'
import CaseLogModal from '../components/CaseLogModal'
import CaseImagesModal from '../components/CaseImagesModal'
import type { TestRun, RunResult } from '../types/history'
import { extractAiEvidence, extractLogText, parseRemark } from '../utils/remarkDisplay'
import { canShowCaseImages, isYuvCase } from '../utils/caseImages'
import { useCaseImageAvailability } from '../hooks/useCaseImageAvailability'
import axios from 'axios'

function formatDuration(seconds: number | undefined): string {
  if (seconds == null) return '-'
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const parts: string[] = []
  if (h > 0) parts.push(`${h}小时`)
  if (m > 0) parts.push(`${m}分`)
  if (s > 0 || parts.length === 0) parts.push(`${s}秒`)
  return parts.join('')
}

function formatDateTime(iso: string | undefined): string {
  if (!iso) return '-'
  const d = new Date(iso)
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}

export default function RunDetailPage() {
  const { runId } = useParams<{ runId: string }>()
  const navigate = useNavigate()
  const [run, setRun] = useState<TestRun | null>(null)
  const [results, setResults] = useState<RunResult[]>([])
  const [loading, setLoading] = useState(true)
  const [logResult, setLogResult] = useState<RunResult | null>(null)
  const [imageResult, setImageResult] = useState<RunResult | null>(null)
  const [statusFilter, setStatusFilter] = useState<string[]>([])

  async function loadDetail() {
    if (!runId) return
    try {
      setLoading(true)
      const res = await getRunDetail(runId)
      setRun(res.data.run)
      setResults(res.data.results ?? [])
    } catch (error) {
      if (axios.isAxiosError(error)) {
        message.error(error.response?.data?.detail || '获取运行详情失败')
      } else {
        message.error('获取运行详情失败')
      }
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadDetail()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId])

  const handleGenerateReport = () => {
    message.info('报告生成功能即将推出')
  }

  // 运行整体状态（详情页头部 Tag，沿用实心色块）
  const runStatusColorMap: Record<string, string> = {
    finished: '#36b37e',
    stopped: '#ff8b00',
    failed: '#de350b',
  }

  const statusColorMap: Record<string, string> = {
    pass: '#36b37e',
    fail: '#de350b',
    nt: '#999999',
    block: '#ff8b00',
    review: '#2f54eb',
    // 内部细粒度状态：导出 Excel 时分别映射为 BLOCK / NT
    hwmismatch: '#b37feb',
    unresolved: '#bfbfbf',
    finished: '#36b37e',
    stopped: '#ff8b00',
    failed: '#de350b',
  }

  const runStatusLabelMap: Record<string, string> = {
    finished: '已完成',
    stopped: '已停止',
    failed: '失败',
  }

  const statusLabelMap: Record<string, string> = {
    pass: '通过',
    fail: '失败',
    nt: 'NT',
    block: '阻塞',
    review: 'Review',
    hwmismatch: '硬件不匹配',
    unresolved: '未决',
    finished: '已完成',
    stopped: '已停止',
    failed: '失败',
  }

  // 用例状态：与「测试界面」用例表格保持一致的 antd Tag 配色与文案
  const caseStatusMap: Record<string, { color: string; label: string }> = {
    PASS: { color: 'green', label: 'Pass' },
    FAIL: { color: 'red', label: 'Fail' },
    NT: { color: 'default', label: 'NT' },
    NA: { color: 'default', label: 'NA' },
    BLOCK: { color: 'orange', label: 'BLOCK' },
    RUNNING: { color: 'processing', label: 'Running' },
    REVIEW: { color: 'blue', label: '待确认' },
  }

  const runStatus = run?.status?.toLowerCase()
  const runStatusColor = runStatusColorMap[runStatus ?? ''] || '#999999'
  const runStatusLabel = runStatusLabelMap[runStatus ?? ''] || run?.status || '-'

  const statusFilterOptions = Object.entries(statusLabelMap)
    .filter(([key]) => !['finished', 'stopped', 'failed'].includes(key))
    .map(([value, label]) => ({ value, label }))

  const filteredResults = statusFilter.length === 0
    ? results
    : results.filter((r) => statusFilter.includes((r.status || '').toLowerCase()))

  const total = run?.total_count ?? 0
  const pass = run?.pass_count ?? 0
  const fail = run?.fail_count ?? 0
  const block = run?.block_count ?? 0
  const passRate = total > 0 ? Math.round((pass / total) * 100) : 0
  const passRateColor = passRate >= 90 ? '#36b37e' : passRate >= 70 ? '#ff8b00' : '#de350b'

  // YUV 用例只要本机已生成 PNG 就展示图片入口，与执行状态无关
  // 按 case_key 索引：同一 case_id 可能同时出现在功能/故障测试表
  const imageAvailability = useCaseImageAvailability(
    results
      .filter((r) => isYuvCase(r.expected_result))
      .map((r) => ({
        case_key: r.case_key,
        case_id: r.case_id,
        source_sheet: r.source_sheet || '',
      })),
    runId,
    run?.excel_filename || '',
    run?.project_id || '',
  )

  const columns = [
    {
      title: '#',
      key: 'index',
      width: 50,
      render: (_: unknown, __: unknown, index: number) => (
        <span style={{ color: '#9ca3af' }}>{index + 1}</span>
      ),
    },
    {
      title: '用例编号',
      dataIndex: 'case_id',
      key: 'case_id',
      width: 130,
      render: (text: string) => (
        <Space size={4} align="start" className="case-cell-content">
          <span>{text}</span>
        </Space>
      ),
    },
    {
      title: '用例描述',
      dataIndex: 'description',
      key: 'description',
      width: 200,
      render: (text: string) => (
        <div className="case-cell-scroll">
          <Tooltip title={text} placement="topLeft">
            <span>{text || '-'}</span>
          </Tooltip>
        </div>
      ),
    },
    {
      title: '优先级',
      dataIndex: 'priority',
      key: 'priority',
      width: 80,
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 120,
      render: (status: string) => {
        const meta = caseStatusMap[(status || '').toUpperCase()]
        return (
          <Tag
            color={meta?.color || 'default'}
            style={{
              fontSize: 14,
              padding: '2px 12px',
              lineHeight: '24px',
              borderRadius: 12,
              fontWeight: 600,
            }}
          >
            {meta?.label || status || '-'}
          </Tag>
        )
      },
    },
    {
      title: '实际结果',
      dataIndex: 'actual_result',
      key: 'actual_result',
      width: 300,
      render: (_text: string, record: RunResult) => {
        // 实际结果栏展示备注中的 AI 判定结果；格式不符合约定时原样展示备注
        const parsed = parseRemark(record.remarks)
        const resultText = parsed.valid ? parsed.aiText : (record.remarks || 'NT')
        const aiStatus = (parsed.aiStatus || '').toLowerCase()
        const color = !parsed.valid ? undefined :
                      aiStatus === 'pass' ? '#36b37e' :
                      aiStatus === 'fail' ? '#de350b' :
                      aiStatus.includes('review') ? '#2f54eb' : undefined
        const hasLog = !!(parsed.valid ? parsed.logText : extractLogText(record.remarks)) || !!record.log_file
        // 硬件不匹配 / 未决：结论不算数，实际结果栏展示细粒度原因
        const internalStatus = (record.status || '').toLowerCase()
        const internalNote = internalStatus === 'hwmismatch'
          ? record.actual_result || '硬件与本板不匹配，结论不计入统计（导出为 BLOCK）'
          : internalStatus === 'unresolved'
            ? record.actual_result || '用例内容未完成，未执行（导出为 NT）'
            : ''

        return (
          <Space size={4} align="start" className="case-cell-content">
            <div className="case-cell-scroll" style={{ flex: 1, minWidth: 0 }}>
              <Tooltip
                title={
                  internalNote || parsed.valid || record.remarks ? (
                    <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-all', maxWidth: 560, fontSize: 12 }}>
                      {internalNote || resultText}
                    </pre>
                  ) : '暂无备注'
                }
                placement="topLeft"
                overlayStyle={{ maxWidth: 600 }}
                overlayInnerStyle={{ whiteSpace: 'pre-wrap' }}
              >
                <span style={{ color: internalNote ? statusColorMap[internalStatus] : color, whiteSpace: 'pre-wrap' }}>
                  {internalNote || resultText}
                </span>
              </Tooltip>
            </div>
            <Tooltip title={hasLog ? '查看执行日志' : '暂无执行日志'}>
              <span style={{ display: 'inline-flex', flexShrink: 0 }}>
                <Button
                  type="text"
                  size="small"
                  icon={<FileTextOutlined />}
                  disabled={!hasLog}
                  onClick={() => setLogResult(record)}
                  style={{ padding: '0 2px', color: '#2f54eb' }}
                />
              </span>
            </Tooltip>
            {canShowCaseImages(record.expected_result, imageAvailability[record.case_key]) && (
              <Tooltip title="查看生成的 YUV 图（PNG）">
                <span style={{ display: 'inline-flex', flexShrink: 0 }}>
                  <Button
                    type="text"
                    size="small"
                    icon={<PictureOutlined />}
                    onClick={() => setImageResult(record)}
                    style={{ padding: '0 2px', color: '#2f54eb' }}
                  />
                </span>
              </Tooltip>
            )}
          </Space>
        )
      },
    },
    {
      title: '预期结果',
      dataIndex: 'expected_result',
      key: 'expected_result',
      width: 200,
      render: (text: string) => (
        <div className="case-cell-scroll">
          <Tooltip title={text} placement="topLeft">
            <span>{text}</span>
          </Tooltip>
        </div>
      ),
    },
    {
      title: '耗时',
      dataIndex: 'duration_seconds',
      key: 'duration_seconds',
      width: 80,
      render: (v: number | undefined) => formatDuration(v),
    },
  ]

  return (
    <div style={{ padding: 24 }}>
      {loading && (
        <div style={{ textAlign: 'center', padding: '48px 0' }}>
          <Spin size="large" tip="加载中..." />
        </div>
      )}

      {!loading && !run && (
        <div style={{ textAlign: 'center', padding: '48px 0' }}>
          <Typography.Text type="secondary">未找到运行记录</Typography.Text>
        </div>
      )}

      {!loading && run && (
        <>
          {/* Toolbar */}
          <Row justify="space-between" style={{ marginBottom: 16 }}>
            <Space>
              <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/records/runs')}>
                返回列表
              </Button>
              <Button icon={<BarChartOutlined />} type="primary" onClick={handleGenerateReport}>
                生成报告
              </Button>
            </Space>
          </Row>

          {/* Metadata */}
          <Card title="运行信息" style={{ marginBottom: 16 }}>
            <Descriptions bordered size="small" column={2}>
              <Descriptions.Item label="执行时间">
                {formatDateTime(run.started_at)} {run.ended_at ? `~ ${formatDateTime(run.ended_at)}` : ''}
              </Descriptions.Item>
              <Descriptions.Item label="耗时">{formatDuration(run.duration_seconds)}</Descriptions.Item>
              <Descriptions.Item label="测试人员">{run.tester_name || '-'}</Descriptions.Item>
              <Descriptions.Item label="用例版本">{run.case_version || run.test_version || '-'}</Descriptions.Item>
              <Descriptions.Item label="测试文件">{run.excel_filename || '-'}</Descriptions.Item>
              <Descriptions.Item label="页签">{run.sheets_used || '-'}</Descriptions.Item>
              <Descriptions.Item label="状态">
                <Tag
                  style={{
                    fontSize: 14,
                    padding: '2px 12px',
                    lineHeight: '24px',
                    borderRadius: 12,
                    fontWeight: 600,
                    color: '#fff',
                    backgroundColor: runStatusColor,
                    border: 'none',
                  }}
                >
                  {runStatusLabel}
                </Tag>
              </Descriptions.Item>
            </Descriptions>
          </Card>

          {/* Statistics */}
          <Row gutter={12} style={{ marginBottom: 16 }}>
            <Col flex="1">
              <Card>
                <Statistic title="总计" value={total} />
              </Card>
            </Col>
            <Col flex="1">
              <Card>
                <Statistic title="通过" value={pass} valueStyle={{ color: '#36b37e' }} />
              </Card>
            </Col>
            <Col flex="1">
              <Card>
                <Statistic title="失败" value={fail} valueStyle={{ color: '#de350b' }} />
              </Card>
            </Col>
            <Col flex="1">
              <Card>
                <Statistic title="阻塞" value={block} valueStyle={{ color: '#ff8b00' }} />
              </Card>
            </Col>
            <Col flex="1">
              <Card>
                <Statistic
                  title="通过率"
                  value={passRate}
                  suffix="%"
                  valueStyle={{ color: passRateColor }}
                />
              </Card>
            </Col>
          </Row>

          {/* Results Table —— 样式与「测试界面」的用例表格保持一致 */}
          <Card title="用例执行结果" className="case-table">
            <div style={{ marginBottom: 12 }}>
              <Space wrap>
                <Typography.Text type="secondary">按状态筛选：</Typography.Text>
                <Select
                  mode="multiple"
                  allowClear
                  style={{ minWidth: 280 }}
                  placeholder="全部用例"
                  value={statusFilter}
                  onChange={(values: string[]) => setStatusFilter(values)}
                  options={statusFilterOptions}
                />
                <Typography.Text type="secondary">
                  共 {results.length} 条，当前 {filteredResults.length} 条
                </Typography.Text>
              </Space>
            </div>
            <Table
              rowKey={(record: RunResult) => record.case_key || record.case_id}
              size="small"
              columns={columns}
              dataSource={filteredResults}
              scroll={{ x: 1200 }}
              pagination={{
                pageSize: 50,
                showTotal: (total: number) => `共 ${total} 条`,
                showSizeChanger: false,
              }}
            />
          </Card>
        </>
      )}

      <CaseLogModal
        open={!!logResult}
        title={logResult ? `执行日志 - ${logResult.case_id}` : undefined}
        log={logResult ? extractLogText(logResult.remarks) : ''}
        status={logResult ? parseRemark(logResult.remarks).aiStatus : ''}
        evidence={logResult ? extractAiEvidence(logResult.remarks) : []}
        path={logResult?.log_file}
        runId={runId}
        caseKey={logResult?.case_key || logResult?.case_id}
        onClose={() => setLogResult(null)}
      />

      <CaseImagesModal
        open={!!imageResult}
        caseId={imageResult?.case_id || null}
        sourceSheet={imageResult?.source_sheet || ''}
        workbook={run?.excel_filename || ''}
        projectId={run?.project_id || ''}
        onClose={() => setImageResult(null)}
      />
    </div>
  )
}
