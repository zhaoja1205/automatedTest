/**
 * 统一项目列表（P4，方案 §6.2）。
 *
 * 数据来自 GET /api/projects/summary：每个项目附带六阶段状态、覆盖率与最近执行。
 */
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Alert, Button, Card, Empty, Modal, Popconfirm, Space, Table, Tag, Tooltip, Typography, message,
} from 'antd'
import {
  ApartmentOutlined, DeleteOutlined, ExportOutlined, PlusOutlined, ReloadOutlined, SwapOutlined,
} from '@ant-design/icons'
import type { ColumnsType } from 'antd/es/table'
import {
  listProjectSummaries,
  type ProjectSummary,
  type StageStat,
} from '../../api/projectApi'
import { deleteTestProject } from '../../api/testProjectApi'
import {
  STAGE_KEYS, STAGE_LABELS, STAGE_SHORT_LABELS, stageStatusMeta, type StageKey,
} from '../../constants/stageStatus'
import {
  firstEnabledStage, getLastProject, getLastStage, stageStatText,
} from './projectHelpers'

const { Text } = Typography

function StageCell({ stage, stat }: { stage: StageKey; stat?: StageStat }) {
  const meta = stageStatusMeta(stat?.status)
  const lines = [
    `${STAGE_LABELS[stage]}：${meta.label}`,
    stageStatText(stage, stat),
    ...(stat?.gate_messages || []),
  ].filter(Boolean)
  return (
    <Tooltip
      title={
        <div style={{ fontSize: 12 }}>
          <div style={{ fontWeight: 600 }}>{lines[0]}</div>
          {lines.slice(1).map((line, i) => <div key={i}>{line}</div>)}
        </div>
      }
    >
      <div
        style={{
          display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2,
          padding: '4px 2px', borderRadius: 4, background: meta.bg,
          border: `1px solid ${meta.color}33`, minWidth: 48,
        }}
      >
        <span style={{ fontSize: 11, color: meta.color, fontWeight: 600 }}>
          {STAGE_SHORT_LABELS[stage]}
        </span>
        <span
          style={{
            width: 10, height: 10, borderRadius: '50%', background: meta.color,
            opacity: stat?.status === 'disabled' ? 0.35 : 1,
          }}
        />
      </div>
    </Tooltip>
  )
}

function pct(numerator?: number, denominator?: number) {
  if (!denominator) return '-'
  return `${Math.round(((numerator || 0) / denominator) * 100)}%`
}

export default function ProjectListPage() {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [exportTarget, setExportTarget] = useState<ProjectSummary | null>(null)
  const currentProjectId = getLastProject() || ''

  const fetchProjects = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const res = await listProjectSummaries()
      setProjects(res.data.projects || [])
    } catch {
      setError('加载项目列表失败，请检查后端服务是否可用')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void fetchProjects() }, [fetchProjects])

  const handleDelete = async (id: string) => {
    try {
      await deleteTestProject(id)
      message.success('已删除')
      void fetchProjects()
    } catch {
      message.error('删除失败')
    }
  }

  const continueStage = (p: ProjectSummary): string => {
    const last = getLastStage(p.project_id)
    if (last && p.stages?.[last]?.enabled) return last
    const firstOpen = STAGE_KEYS.find(
      (k) => p.stages?.[k]?.enabled && p.stages?.[k]?.status !== 'ready',
    )
    return firstOpen || firstEnabledStage(p.scope)
  }

  const columns: ColumnsType<ProjectSummary> = [
    {
      title: '项目名称',
      key: 'name',
      width: 260,
      render: (_: unknown, r) => (
        <Space direction="vertical" size={0}>
          <Space size={4}>
            <Button
              type="link"
              style={{ padding: 0, fontWeight: 600 }}
              onClick={() => navigate(`/projects/${r.project_id}/${continueStage(r)}`)}
            >
              {r.name || r.project_id}
            </Button>
            {r.project_id === currentProjectId ? <Tag color="blue">当前项目</Tag> : null}
          </Space>
          <Space size={4} wrap>
            {r.project_code ? <Tag>{r.project_code}</Tag> : <Text type="secondary">未设代号</Text>}
            {r.platform ? <Tag color="blue">平台：{r.platform}</Tag> : <Tag>未绑定平台</Tag>}
            {r.trace_policy === 'strict' ? <Tag color="orange">严格追溯</Tag> : null}
          </Space>
        </Space>
      ),
    },
    {
      title: '阶段进度',
      key: 'stages',
      width: 340,
      render: (_: unknown, r) => (
        <Space size={4} wrap>
          {STAGE_KEYS.map((stage) => (
            <StageCell key={stage} stage={stage} stat={r.stages?.[stage]} />
          ))}
        </Space>
      ),
    },
    {
      title: '需求数',
      key: 'req_total',
      width: 80,
      align: 'center',
      render: (_: unknown, r) => r.coverage?.requirements_total ?? 0,
    },
    {
      title: '需求测试覆盖率',
      key: 'req_cov',
      width: 130,
      align: 'center',
      render: (_: unknown, r) => pct(
        r.coverage?.requirements_with_sw_test,
        r.coverage?.requirements_total,
      ),
    },
    {
      title: 'SWE.6 通过率',
      key: 'pass_rate',
      width: 120,
      align: 'center',
      render: (_: unknown, r) => {
        const tot = r.coverage?.sw_cases_total || 0
        const rate = r.coverage?.requirements_sw_test_pass_rate
        if (!tot) return '-'
        return `${rate ?? 0}%`
      },
    },
    {
      title: '最近执行',
      key: 'last_run',
      width: 170,
      render: (_: unknown, r) => (r.last_run_at
        ? <span>{r.last_run_at}</span>
        : <Text type="secondary">暂无执行</Text>),
    },
    {
      title: '操作',
      key: 'actions',
      width: 210,
      fixed: 'right',
      render: (_: unknown, r) => (
        <Space size={2}>
          <Button
            type="link"
            size="small"
            icon={<SwapOutlined />}
            onClick={() => navigate(`/projects/${r.project_id}/${continueStage(r)}`)}
          >
            切换
          </Button>
          <Button
            type="link"
            size="small"
            icon={<ExportOutlined />}
            onClick={() => setExportTarget(r)}
          >
            导出
          </Button>
          <Popconfirm title="删除此项目及其全部数据？" onConfirm={() => handleDelete(r.project_id)}>
            <Button type="link" size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
    },
  ]

  const exportItems: Array<{ stage: string; label: string; desc: string }> = [
    { stage: 'swe1', label: 'SWE.1 需求文档', desc: '在 SWE.1 阶段页导出需求规格 docx' },
    { stage: 'swe2', label: 'SWE.2 架构文档', desc: '在 SWE.2 阶段页导出架构设计 docx' },
    { stage: 'swe3', label: 'SWE.3 详细设计文档', desc: '在 SWE.3 阶段页导出详细设计 docx' },
    { stage: 'swe6', label: 'SWE.6 测试报告', desc: '在 SWE.6 阶段页下载结果 Excel / 摘要报告' },
    { stage: 'trace', label: '追溯矩阵 SVG', desc: '在追溯页导出覆盖矩阵图表' },
  ]

  return (
    <div style={{ padding: 24 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div>
          <h2 style={{ margin: 0 }}>
            <ApartmentOutlined style={{ marginRight: 8 }} />
            项目列表
          </h2>
          <Text type="secondary">统一管理 SWE.1～SWE.6 全阶段与追溯数据</Text>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void fetchProjects()} loading={loading}>
            刷新
          </Button>
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => navigate('/projects/new')}
          >
            新建项目
          </Button>
        </Space>
      </div>

      {error ? <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} /> : null}

      <Card>
        <Table
          rowKey="project_id"
          size="small"
          loading={loading}
          columns={columns}
          dataSource={projects}
          pagination={{ pageSize: 20, showSizeChanger: false }}
          scroll={{ x: 1250 }}
          locale={{
            emptyText: (
              <Empty description="还没有项目，先新建一个项目开始 SWE.1">
                <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/projects/new')}>
                  新建项目
                </Button>
              </Empty>
            ),
          }}
        />
      </Card>

      <Modal
        title={exportTarget ? `导出物 - ${exportTarget.name}` : '可导出物'}
        open={!!exportTarget}
        footer={null}
        onCancel={() => setExportTarget(null)}
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          {exportItems.map((item) => (
            <Card
              key={item.stage}
              size="small"
              hoverable
              onClick={() => {
                if (!exportTarget) return
                setExportTarget(null)
                navigate(`/projects/${exportTarget.project_id}/${item.stage}`)
              }}
            >
              <Space direction="vertical" size={0}>
                <Text strong>{item.label}</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>{item.desc}</Text>
              </Space>
            </Card>
          ))}
        </Space>
      </Modal>
    </div>
  )
}
