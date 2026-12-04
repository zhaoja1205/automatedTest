/**
 * SWE.3 第 3 章 模块构成追溯编辑器。
 *
 * 表格：SWE.1 | 需求描述 | SWE.2 | 对应组件 | 功能模块图中的类 | SWE.3
 * 数据与 SWE.2 映射表关联：点「从 SWE.2 派生」按映射表刷新行，
 * 并从各 SWE.3 模块的类自动回填「类 / SWE.3」两列（手工填过的值保留）。
 */
import { Table, Input, Button, Space, Popconfirm, Card, Tooltip, message } from 'antd'
import { PlusOutlined, DeleteOutlined, SyncOutlined } from '@ant-design/icons'
import type { Swe3Composition, Swe3CompositionRow } from '../../../types/aspice'

interface Props {
  composition: Swe3Composition
  onChange: (composition: Swe3Composition) => void
  /** 「从 SWE.2 派生」回调：由外层调后端 /swe3/generate 后用返回的行更新 composition */
  onDerive?: () => Promise<void>
  deriving?: boolean
}

export default function ModuleCompositionEditor({ composition, onChange, onDerive, deriving }: Props) {
  const rows = composition.composition_rows || []

  const updateRow = (idx: number, field: keyof Swe3CompositionRow, value: string) => {
    const updated = [...rows]
    updated[idx] = { ...updated[idx], [field]: value }
    onChange({ ...composition, composition_rows: updated })
  }

  const addRow = () => {
    onChange({
      ...composition,
      composition_rows: [...rows, {
        swe1_id: '', req_desc: '', swe2_id: '', component: '', classes: '', swe3_ids: '',
      }],
    })
  }

  const deleteRow = (idx: number) => {
    onChange({ ...composition, composition_rows: rows.filter((_, i) => i !== idx) })
  }

  const handleDerive = async () => {
    if (!onDerive) return
    try {
      await onDerive()
    } catch (e: any) {
      message.error(e?.response?.data?.detail || e?.message || '派生失败')
    }
  }

  const deriveButton = onDerive ? (
    <Tooltip title={'按 SWE.2 映射表刷新本表：每条映射一行；'
      + '「类」「SWE.3」两列从各模块已维护的类自动回填，已手工填写的值不会被覆盖。'}>
      <Button size="small" icon={<SyncOutlined />} loading={deriving} onClick={handleDerive}>
        从 SWE.2 派生
      </Button>
    </Tooltip>
  ) : null

  const columns = [
    { title: 'SWE.1', dataIndex: 'swe1_id', key: 'swe1_id', width: 160,
      render: (v: string, _r: Swe3CompositionRow, idx: number) =>
        <Input size="small" value={v} onChange={(e) => updateRow(idx, 'swe1_id', e.target.value)} /> },
    { title: '需求描述', dataIndex: 'req_desc', key: 'req_desc',
      render: (v: string, _r: Swe3CompositionRow, idx: number) =>
        <Input size="small" value={v} onChange={(e) => updateRow(idx, 'req_desc', e.target.value)} /> },
    { title: 'SWE.2', dataIndex: 'swe2_id', key: 'swe2_id', width: 190,
      render: (v: string, _r: Swe3CompositionRow, idx: number) =>
        <Input size="small" value={v} onChange={(e) => updateRow(idx, 'swe2_id', e.target.value)} /> },
    { title: '对应组件', dataIndex: 'component', key: 'component', width: 140,
      render: (v: string, _r: Swe3CompositionRow, idx: number) =>
        <Input size="small" value={v} onChange={(e) => updateRow(idx, 'component', e.target.value)} /> },
    { title: '类', dataIndex: 'classes', key: 'classes', width: 180,
      render: (v: string, _r: Swe3CompositionRow, idx: number) =>
        <Input size="small" value={v} onChange={(e) => updateRow(idx, 'classes', e.target.value)} /> },
    { title: 'SWE.3', dataIndex: 'swe3_ids', key: 'swe3_ids', width: 240,
      render: (v: string, _r: Swe3CompositionRow, idx: number) =>
        <Input size="small" value={v} onChange={(e) => updateRow(idx, 'swe3_ids', e.target.value)} /> },
    { title: '操作', key: 'actions', width: 60,
      render: (_: unknown, _r: Swe3CompositionRow, idx: number) =>
        <Popconfirm title="删除此行？" onConfirm={() => deleteRow(idx)}>
          <Button type="link" size="small" danger icon={<DeleteOutlined />} />
        </Popconfirm> },
  ]

  return (
    <Card size="small">
      <div style={{ marginBottom: 12 }}>
        <div style={{ marginBottom: 4, fontWeight: 500 }}>3.1 功能概述</div>
        <Input.TextArea rows={2} value={composition.function_overview}
          onChange={(e) => onChange({ ...composition, function_overview: e.target.value })} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <div style={{ fontWeight: 500 }}>3.2 模块构成追溯表</div>
        <Space>
          {deriveButton}
          <Button size="small" icon={<PlusOutlined />} onClick={addRow}>添加行</Button>
        </Space>
      </div>
      <Table
        rowKey={(_, idx) => String(idx)}
        columns={columns}
        dataSource={rows}
        pagination={rows.length > 20 ? { pageSize: 20 } : false}
        size="small"
        scroll={{ x: 1100 }}
      />
    </Card>
  )
}
