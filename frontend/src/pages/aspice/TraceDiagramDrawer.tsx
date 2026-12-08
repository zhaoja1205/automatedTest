/**
 * ASPICE 溯源图抽屉。
 *
 * 前置条件：SWE.1 / SWE.2 / SWE.3 三层都具备才出图，缺层时给出明确提示，
 * 不会给出残缺的图。
 *
 * 三个页签：
 *   1. 溯源树   —— PlantUML mindmap（OR → R → A，可下钻到 D）
 *   2. 覆盖矩阵 —— 行=需求，列=组件，● 到 SWE.3 / ○ 仅到 SWE.2 / - 断链
 *   3. 全链路   —— 四列静态 Sankey（OR | R | A | D）
 *
 * 已取消 / NA / 关闭组件的需求不会出现在任何一张图里，顶部如实给出排除统计。
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Checkbox, Drawer, Empty, Select, Space, Spin, Statistic, Table, Tabs, Tag, Typography, message,
} from 'antd'
import { DownloadOutlined, ReloadOutlined } from '@ant-design/icons'
import {
  getTraceMatrix,
  getTraceMatrixSvgUrl,
  getTraceModel,
  getTracePuml,
  getTraceSankeySvgUrl,
} from '../../api/aspiceApi'
import type { TraceCoverage, TraceGate, TraceMatrix, TraceModel } from '../../api/aspiceApi'
import { plantUmlToUrl } from '../../utils/cppFlowchart'

const { Text } = Typography

type Level = 'req' | 'arch' | 'detail'

function download(url: string, filename: string) {
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
}

export default function TraceDiagramDrawer({
  projectId, projectName, open, onClose,
}: {
  projectId: string | null
  projectName?: string
  open: boolean
  onClose: () => void
}) {
  const [loading, setLoading] = useState(false)
  const [gate, setGate] = useState<TraceGate | null>(null)
  const [model, setModel] = useState<TraceModel | null>(null)
  const [matrix, setMatrix] = useState<TraceMatrix | null>(null)
  const [level, setLevel] = useState<Level>('arch')
  const [showDesc, setShowDesc] = useState(true)
  const [puml, setPuml] = useState('')
  const [pumlLoading, setPumlLoading] = useState(false)

  const load = useCallback(async () => {
    if (!projectId) return
    setLoading(true)
    try {
      const res = await getTraceModel(projectId)
      setModel(res.data)
      const g: TraceGate = {
        ready: res.data.ready,
        missing: res.data.missing,
        messages: res.data.messages,
        stats: {
          swe1_traceable: res.data.coverage.requirements_total,
          swe1_total: res.data.coverage.requirements_total + res.data.coverage.excluded_requirements,
          swe2_mappings: res.data.coverage.arch_total,
          swe3_details: res.data.coverage.detail_total,
        },
      }
      setGate(g)
      if (res.data.ready) {
        const m = await getTraceMatrix(projectId)
        setMatrix(m.data.matrix)
        const p = await getTracePuml(projectId, level, showDesc)
        setPuml(p.data.puml)
      }
    } catch {
      message.error('加载溯源数据失败')
    } finally {
      setLoading(false)
    }
  }, [projectId, level, showDesc])

  useEffect(() => {
    if (open && projectId) void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, projectId])

  const changeLevel = async (next: Level) => {
    if (!projectId) return
    setLevel(next)
    setPumlLoading(true)
    try {
      const p = await getTracePuml(projectId, next, showDesc)
      setPuml(p.data.puml)
    } catch {
      message.error('切换溯源层级失败')
    } finally {
      setPumlLoading(false)
    }
  }

  const pumlUrl = useMemo(() => (puml ? plantUmlToUrl(puml, 'svg') : ''), [puml])
  const cov: TraceCoverage | undefined = model?.coverage

  const matrixColumns = useMemo(() => {
    if (!matrix) return []
    const head = [
      { title: 'SWE.1 需求', dataIndex: 'req_id', key: 'req_id', width: 190, fixed: 'left' as const },
    ]
    const cols = matrix.columns.map(c => ({
      title: <span title={c.name}>{c.id}</span>,
      dataIndex: ['cells', c.id],
      key: c.id,
      width: 64,
      align: 'center' as const,
      render: (v?: number) => {
        if (v === 2) return <span style={{ color: '#16a34a' }}>●</span>
        if (v === 1) return <span style={{ color: '#f59e0b' }}>○</span>
        return <span style={{ color: '#d1d5db' }}>-</span>
      },
    }))
    return [...head, ...cols]
  }, [matrix])

  return (
    <Drawer
      title={<Space>溯源图 {projectName ? <Text type="secondary">{projectName}</Text> : null}</Space>}
      open={open}
      onClose={onClose}
      width={1180}
      destroyOnClose
      extra={
        <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
          刷新
        </Button>
      }
    >
      {loading && !gate ? (
        <div style={{ textAlign: 'center', padding: 60 }}><Spin /></div>
      ) : !gate?.ready ? (
        <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
          <Alert
            type="warning"
            showIcon
            message="暂不满足生成溯源图的条件"
            description={
              <ul style={{ margin: '8px 0 0', paddingLeft: 20 }}>
                {(gate?.messages ?? ['尚未读取到项目数据']).map((m, i) => <li key={i}>{m}</li>)}
              </ul>
            }
          />
          <Text type="secondary">
            溯源图要求 SWE.1 需求、SWE.2 映射、SWE.3 详细设计三层都具备；缺任一层时生成的图会断链。
          </Text>
        </Space>
      ) : (
        <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
          <Space size="large" wrap>
            <Statistic title="可溯源需求" value={cov?.requirements_total ?? 0} />
            <Statistic title="已到 SWE.2" value={cov?.requirements_with_arch ?? 0} />
            <Statistic title="已到 SWE.3" value={cov?.requirements_with_detail ?? 0} />
            <Statistic title="SWE.2 组件映射" value={cov?.arch_total ?? 0} />
            <Statistic title="SWE.3 明细节点" value={cov?.detail_total ?? 0} />
          </Space>

          <Alert
            type="info"
            showIcon
            message={
              <Space size={6} wrap>
                <span>已排除：</span>
                <Tag color="default">取消 / NA 需求 {cov?.excluded_requirements ?? 0} 条</Tag>
                <Tag color="default">关闭组件 {cov?.excluded_components ?? 0} 个</Tag>
                <Tag color="default">指向取消需求的映射 {cov?.mappings_to_cancelled ?? 0} 条</Tag>
                <Tag color="default">关闭组件的映射 {cov?.mappings_to_disabled ?? 0} 条</Tag>
              </Space>
            }
          />

          <Tabs
            items={[
              {
                key: 'tree',
                label: '溯源树',
                children: (
                  <Space direction="vertical" size="small" style={{ display: 'flex' }}>
                    <Space wrap>
                      <Select
                        value={level}
                        style={{ width: 220 }}
                        onChange={v => void changeLevel(v as Level)}
                        options={[
                          { value: 'req', label: 'OR → 需求（SWE.1）' },
                          { value: 'arch', label: 'OR → 需求 → 组件（SWE.2）' },
                          { value: 'detail', label: '下钻到详细设计（SWE.3）' },
                        ]}
                      />
                      <Button
                        icon={<DownloadOutlined />}
                        disabled={!pumlUrl}
                        onClick={() => download(pumlUrl, `溯源图-${level}.svg`)}
                      >
                        导出 SVG
                      </Button>
                      <Checkbox checked={showDesc} onChange={(e) => setShowDesc(e.target.checked)}>
                        显示需求描述
                      </Checkbox>
                      {level === 'detail' ? (
                        <Text type="warning">明细节点较多，图可能过宽，建议按需求导出</Text>
                      ) : null}
                    </Space>
                    {pumlLoading ? <Spin /> : null}
                    {pumlUrl ? (
                      <div style={{ overflow: 'auto', maxHeight: 'calc(100vh - 380px)', border: '1px solid #f0f0f0', borderRadius: 6, padding: 8 }}>
                        <img src={pumlUrl} alt="溯源图" style={{ maxWidth: 'none' }} />
                      </div>
                    ) : <Empty description="暂无溯源图" />}
                  </Space>
                ),
              },
              {
                key: 'matrix',
                label: '覆盖矩阵',
                children: (
                  <Space direction="vertical" size="small" style={{ display: 'flex' }}>
                    <Space wrap>
                      <Text type="secondary">
                        ● 已落地到 SWE.3　○ 仅到 SWE.2　- 无映射（断链）
                      </Text>
                      {projectId ? (
                        <Button
                          icon={<DownloadOutlined />}
                          onClick={() => download(getTraceMatrixSvgUrl(projectId), '溯源覆盖矩阵.svg')}
                        >
                          导出 SVG
                        </Button>
                      ) : null}
                    </Space>
                    <Table
                      rowKey="req_id"
                      size="small"
                      bordered
                      columns={matrixColumns}
                      dataSource={matrix?.rows ?? []}
                      scroll={{ x: 'max-content', y: 'calc(100vh - 440px)' }}
                      pagination={{ pageSize: 50, size: 'small', showSizeChanger: false }}
                      expandable={{
                        expandedRowRender: (row) => {
                          const req = model?.requirements.find(r => r.id === row.req_id)
                          return <Text type="secondary">{req?.text || req?.title || '（无需求原文）'}</Text>
                        },
                      }}
                    />
                  </Space>
                ),
              },
              {
                key: 'sankey',
                label: '全链路',
                children: projectId ? (
                  <Space direction="vertical" size="small" style={{ display: 'flex' }}>
                    <Space wrap>
                      <Text type="secondary">四列联动：OR → SWE.1 → SWE.2 → SWE.3，超量时截断展示</Text>
                      <Button
                        icon={<DownloadOutlined />}
                        onClick={() => download(getTraceSankeySvgUrl(projectId), '溯源全链路.svg')}
                      >
                        导出 SVG
                      </Button>
                    </Space>
                    <div style={{ overflow: 'auto', maxHeight: 'calc(100vh - 380px)', border: '1px solid #f0f0f0', borderRadius: 6 }}>
                      <img src={getTraceSankeySvgUrl(projectId)} alt="溯源全链路" style={{ maxWidth: 'none' }} />
                    </div>
                  </Space>
                ) : <Empty />,
              },
            ]}
          />
        </Space>
      )}
    </Drawer>
  )
}
