/**
 * 项目追溯页（P4，方案 §6.5）。
 *
 * 内容：
 *  - 覆盖概览（需求 / 架构 / 详设 / 四层测试）
 *  - 覆盖矩阵：行=需求，列=SWE.2 组件 + SWE.3 详设 + SWE.4 单元 + SWE.5 集成 + SWE.6 软测
 *  - 未覆盖 / 未关联清单，按阶段分组，可直达对应阶段
 *  - 6 列全链路桑基图
 *  - 现有溯源树 / 覆盖矩阵图抽屉（TraceDiagramDrawer）
 *  - 关联管理（手工新增 / 删除 / 自动关联）
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Card, Col, Empty, Input, Row, Select, Space, Statistic, Table, Tabs, Tag, Tooltip,
  Typography, message,
} from 'antd'
import {
  ApartmentOutlined, DeleteOutlined, LinkOutlined, ReloadOutlined, ThunderboltOutlined,
} from '@ant-design/icons'
import {
  getTraceMatrix, getTraceModel, getTraceSankeySvgUrl,
} from '../../api/aspiceApi'
import type { TraceMatrix, TraceModel } from '../../api/aspiceApi'
import {
  addProjectLinks,
  autoProjectLinks,
  deleteProjectLink,
  getTraceSummary,
  listProjectLinks,
  type ProjectLink,
} from '../../api/projectApi'
import TraceDiagramDrawer from '../aspice/TraceDiagramDrawer'

const { Text, Title } = Typography

const NODE_TYPE_OPTIONS = [
  { value: 'swe1_req', label: 'SWE.1 需求 (swe1_req)' },
  { value: 'swe2_arch', label: 'SWE.2 架构 (swe2_arch)' },
  { value: 'swe3_detail', label: 'SWE.3 详设 (swe3_detail)' },
  { value: 'swe4_case', label: 'SWE.4 单元用例 (swe4_case)' },
  { value: 'swe5_case', label: 'SWE.5 集成用例 (swe5_case)' },
  { value: 'swe6_case', label: 'SWE.6 软测用例 (swe6_case)' },
]

const NODE_TYPE_COLORS: Record<string, string> = {
  swe1_req: 'blue',
  swe2_arch: 'cyan',
  swe3_detail: 'purple',
  swe4_case: 'geekblue',
  swe5_case: 'gold',
  swe6_case: 'green',
}

interface UnlinkedGroup {
  key: string
  label: string
  stage: string
  action: string
  items: string[]
}

export default function ProjectTracePage({
  projectId,
  onNavigateStage,
}: {
  projectId: string
  onNavigateStage: (stage: string) => void
}) {
  const [loading, setLoading] = useState(false)
  const [summary, setSummary] = useState<Awaited<ReturnType<typeof getTraceSummary>>['data'] | null>(null)
  const [matrix, setMatrix] = useState<TraceMatrix | null>(null)
  const [matrixMessages, setMatrixMessages] = useState<string[]>([])
  const [model, setModel] = useState<TraceModel | null>(null)
  const [links, setLinks] = useState<ProjectLink[]>([])
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [acting, setActing] = useState(false)

  // 手工新增关联表单
  const [fromType, setFromType] = useState('swe6_case')
  const [fromId, setFromId] = useState('')
  const [toType, setToType] = useState('swe1_req')
  const [toId, setToId] = useState('')
  const [relation, setRelation] = useState('tests')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [summaryRes, modelRes, linksRes] = await Promise.all([
        getTraceSummary(projectId),
        getTraceModel(projectId),
        listProjectLinks(projectId),
      ])
      setSummary(summaryRes.data)
      setModel(modelRes.data)
      setLinks(linksRes.data.links || [])
      try {
        const matrixRes = await getTraceMatrix(projectId)
        setMatrix(matrixRes.data.matrix)
        setMatrixMessages(matrixRes.data.messages || [])
      } catch {
        setMatrix(null)
        setMatrixMessages(['暂无法生成覆盖矩阵'])
      }
    } catch {
      message.error('加载追溯数据失败')
    } finally {
      setLoading(false)
    }
  }, [projectId])

  useEffect(() => { void load() }, [load])

  const coverage = summary?.coverage || {}
  const unlinked = summary?.unlinked || {}

  const groups: UnlinkedGroup[] = useMemo(() => {
    const pick = (key: string): string[] => {
      const raw = (unlinked as Record<string, unknown>)[key]
      return Array.isArray(raw) ? raw.map((x) => (typeof x === 'string' ? x : (x as { id?: string })?.id || JSON.stringify(x))) : []
    }
    return [
      { key: 'requirements', label: '需求未关联 SWE.6 测试用例', stage: 'swe6', action: '去补用例 / 去关联', items: pick('requirements') },
      { key: 'arch', label: '架构未关联 SWE.5 集成用例', stage: 'swe5', action: '去关联', items: pick('arch') },
      { key: 'details', label: '详设未关联 SWE.4 单元用例', stage: 'swe4', action: '去关联', items: pick('details') },
      { key: 'cases', label: '用例未关联上游节点', stage: 'swe6', action: '去关联', items: pick('cases') },
    ]
  }, [unlinked])

  const matrixColumns = useMemo(() => {
    if (!matrix) return []
    const head = [
      { title: 'SWE.1 需求', dataIndex: 'req_id', key: 'req_id', width: 190, fixed: 'left' as const },
    ]
    const cols = matrix.columns.map((c) => ({
      title: <span title={c.name}>{c.id === 'swe3_detail' || c.id === 'swe4' || c.id === 'swe5' || c.id === 'swe6' ? c.name : c.id}</span>,
      dataIndex: ['cells', c.id],
      key: c.id,
      width: c.id.startsWith('swe') ? 84 : 64,
      align: 'center' as const,
      render: (v?: number) => {
        if (v === 2) return <span style={{ color: '#16a34a' }}>●</span>
        if (v === 1) return <span style={{ color: '#f59e0b' }}>○</span>
        return <span style={{ color: '#d1d5db' }}>-</span>
      },
    }))
    return [...head, ...cols]
  }, [matrix])

  const handleAddLink = async () => {
    if (!fromType || !fromId.trim() || !toType || !toId.trim()) {
      message.warning('请填写完整的 from / to 节点')
      return
    }
    try {
      const res = await addProjectLinks(projectId, [{
        from_type: fromType,
        from_id: fromId.trim(),
        to_type: toType,
        to_id: toId.trim(),
        relation,
        source: 'manual',
      }])
      message.success(`已新增 ${res.data.added?.length ?? 0} 条关联${res.data.skipped?.length ? `，跳过重复 ${res.data.skipped.length} 条` : ''}`)
      setFromId('')
      setToId('')
      void load()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(typeof detail === 'string' && detail ? detail : '新增关联失败')
    }
  }

  const handleAutoLink = async () => {
    setActing(true)
    try {
      const res = await autoProjectLinks(projectId)
      message.success(`自动关联完成：新增 ${res.data.added ?? 0} 条，跳过 ${res.data.skipped ?? 0} 条`)
      void load()
    } catch {
      message.error('自动关联失败')
    } finally {
      setActing(false)
    }
  }

  const handleDeleteLink = async (linkId: string) => {
    try {
      await deleteProjectLink(projectId, linkId)
      message.success('已删除关联')
      void load()
    } catch {
      message.error('删除关联失败')
    }
  }

  const gateMessages = [...(summary?.messages || []), ...(summary?.gate_messages || [])]

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <Space>
          <Title level={5} style={{ margin: 0 }}>
            <ApartmentOutlined style={{ marginRight: 6 }} />
            全链路追溯
          </Title>
          {summary?.ready ? <Tag color="green">追溯链路完整</Tag> : <Tag color="orange">追溯链路有缺口</Tag>}
        </Space>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>刷新</Button>
          <Button type="primary" icon={<ThunderboltOutlined />} loading={acting} onClick={() => void handleAutoLink()}>
            自动关联
          </Button>
          <Button icon={<LinkOutlined />} onClick={() => setDrawerOpen(true)}>打开溯源图</Button>
        </Space>
      </div>

      {gateMessages.length > 0 ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message={gateMessages.join('；')}
        />
      ) : null}

      <Row gutter={12} style={{ marginBottom: 12 }}>
        <Col flex="1"><Card size="small"><Statistic title="需求总数" value={Number(coverage.requirements_total ?? 0)} /></Card></Col>
        <Col flex="1"><Card size="small"><Statistic title="需求到架构" value={Number(coverage.requirements_with_arch ?? 0)} /></Card></Col>
        <Col flex="1"><Card size="small"><Statistic title="需求到详设" value={Number(coverage.requirements_with_detail ?? 0)} /></Card></Col>
        <Col flex="1"><Card size="small"><Statistic title="详设已关联单元" value={Number(coverage.details_with_unit_test ?? 0)} /></Card></Col>
        <Col flex="1"><Card size="small"><Statistic title="架构已关联集成" value={Number(coverage.arch_with_integration_test ?? 0)} /></Card></Col>
        <Col flex="1"><Card size="small"><Statistic title="需求已有软测" value={Number(coverage.requirements_with_sw_test ?? 0)} /></Card></Col>
        <Col flex="1"><Card size="small"><Statistic title="软测通过率" value={Number(coverage.requirements_sw_test_pass_rate ?? 0)} suffix="%" /></Card></Col>
      </Row>

      <Tabs
        items={[
          {
            key: 'matrix',
            label: '覆盖矩阵',
            children: (
              <Space direction="vertical" size="small" style={{ display: 'flex', width: '100%' }}>
                <Space wrap>
                  <Text type="secondary">
                    ● 已落地到 SWE.3　○ 仅到 SWE.2　- 未关联；右侧四列为 SWE.3 详设 / SWE.4 单元 / SWE.5 集成 / SWE.6 软测
                  </Text>
                </Space>
                {matrixMessages.length > 0 ? (
                  <Alert type="info" showIcon message={matrixMessages.join('；')} />
                ) : null}
                <Table
                  rowKey="req_id"
                  size="small"
                  bordered
                  loading={loading}
                  columns={matrixColumns as never}
                  dataSource={matrix?.rows ?? []}
                  scroll={{ x: 'max-content', y: 520 }}
                  pagination={{ pageSize: 50, size: 'small', showSizeChanger: false }}
                  locale={{ emptyText: <Empty description="暂无需求矩阵数据" /> }}
                  expandable={{
                    expandedRowRender: (row: { req_id: string }) => {
                      const req = model?.requirements.find((r) => r.id === row.req_id)
                      return <Text type="secondary">{req?.text || req?.title || '（无需求原文）'}</Text>
                    },
                  }}
                />
              </Space>
            ),
          },
          {
            key: 'unlinked',
            label: `未覆盖清单 (${groups.reduce((n, g) => n + g.items.length, 0)})`,
            children: (
              <Space direction="vertical" style={{ width: '100%' }} size={12}>
                {groups.map((g) => (
                  <Card
                    key={g.key}
                    size="small"
                    title={`${g.label}（${g.items.length}）`}
                    extra={(
                      <Button size="small" type="link" onClick={() => onNavigateStage(g.stage)}>
                        {g.action} →
                      </Button>
                    )}
                  >
                    {g.items.length === 0 ? (
                      <Text type="secondary">无</Text>
                    ) : (
                      <Space size={4} wrap>
                        {g.items.map((id) => (
                          <Tooltip key={id} title={id}>
                            <Tag>{id}</Tag>
                          </Tooltip>
                        ))}
                      </Space>
                    )}
                  </Card>
                ))}
              </Space>
            ),
          },
          {
            key: 'sankey',
            label: '全链路桑基图',
            children: (
              <Space direction="vertical" style={{ width: '100%' }}>
                <Text type="secondary">
                  从 OR → 需求 → 架构 → 详设 → SWE.4/5/6 测试用例的全链路流量图
                </Text>
                <div style={{ overflow: 'auto', border: '1px solid #f0f0f0', borderRadius: 6, padding: 8, textAlign: 'center' }}>
                  <img
                    src={`${getTraceSankeySvgUrl(projectId)}&t=${Date.now()}`}
                    alt="全链路桑基图"
                    style={{ maxWidth: '100%' }}
                    onError={(e) => { (e.target as HTMLImageElement).style.display = 'none' }}
                  />
                </div>
              </Space>
            ),
          },
          {
            key: 'links',
            label: `关联管理 (${links.length})`,
            children: (
              <Space direction="vertical" style={{ width: '100%' }} size={12}>
                <Card size="small" title="新增手工关联">
                  <Space wrap>
                    <Select style={{ width: 200 }} value={fromType} onChange={setFromType} options={NODE_TYPE_OPTIONS} />
                    <Input style={{ width: 180 }} placeholder="from 节点 ID" value={fromId} onChange={(e) => setFromId(e.target.value)} />
                    <Text>→</Text>
                    <Select style={{ width: 200 }} value={toType} onChange={setToType} options={NODE_TYPE_OPTIONS} />
                    <Input style={{ width: 180 }} placeholder="to 节点 ID" value={toId} onChange={(e) => setToId(e.target.value)} />
                    <Select
                      style={{ width: 110 }}
                      value={relation}
                      onChange={setRelation}
                      options={[
                        { value: 'tests', label: 'tests' },
                        { value: 'relates', label: 'relates' },
                      ]}
                    />
                    <Button type="primary" onClick={() => void handleAddLink()}>新增</Button>
                  </Space>
                </Card>
                <Table
                  rowKey="id"
                  size="small"
                  loading={loading}
                  dataSource={links}
                  pagination={{ pageSize: 20, showSizeChanger: false }}
                  locale={{ emptyText: <Empty description="暂无关联，可点击「自动关联」或手工新增" /> }}
                  columns={[
                    {
                      title: '来源节点', key: 'from', width: 260,
                      render: (_, r: ProjectLink) => (
                        <Space size={4} wrap>
                          <Tag color={NODE_TYPE_COLORS[r.from_type] || 'default'}>{r.from_type}</Tag>
                          <Text code>{r.from_id}</Text>
                          {r.case_version ? <Tag>{r.case_version}</Tag> : null}
                        </Space>
                      ),
                    },
                    { title: '关系', dataIndex: 'relation', key: 'relation', width: 90 },
                    {
                      title: '目标节点', key: 'to', width: 260,
                      render: (_, r: ProjectLink) => (
                        <Space size={4} wrap>
                          <Tag color={NODE_TYPE_COLORS[r.to_type] || 'default'}>{r.to_type}</Tag>
                          <Text code>{r.to_id}</Text>
                        </Space>
                      ),
                    },
                    { title: '来源', dataIndex: 'source', key: 'source', width: 90,
                      render: (v: string) => <Tag color={v === 'auto' ? 'green' : 'blue'}>{v === 'auto' ? '自动' : '手工'}</Tag> },
                    { title: '创建时间', dataIndex: 'created_at', key: 'created_at', width: 160 },
                    {
                      title: '操作', key: 'actions', width: 80,
                      render: (_, r: ProjectLink) => (
                        <Button size="small" type="link" danger icon={<DeleteOutlined />}
                          onClick={() => void handleDeleteLink(r.id)} />
                      ),
                    },
                  ]}
                />
              </Space>
            ),
          },
        ]}
      />

      <TraceDiagramDrawer
        projectId={projectId}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
      />
    </div>
  )
}
