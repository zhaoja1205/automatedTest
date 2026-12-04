/**
 * SWE.3 第 13 章 共通定义编辑器。
 *
 * Tabs：常量 / 变量 / 枚举 / 结构体 / 配置文件。
 * 每类用行内编辑表格；枚举/结构体支持嵌套的值列表字段。
 */
import { useState } from 'react'
import {
  Tabs, Table, Input, Button, Space, Popconfirm, Card, Tag, Collapse, Tooltip,
} from 'antd'
import { PlusOutlined, DeleteOutlined } from '@ant-design/icons'
import type { TableRowSelection } from 'antd/es/table/interface'
import type {
  Swe3CommonDefs, Swe3CommonConstant, Swe3CommonVariable,
  Swe3EnumValue, Swe3Structure, Swe3StructField, Swe3ConfigFile,
} from '../../../types/aspice'

interface Props {
  commonDefs: Swe3CommonDefs
  onChange: (cd: Swe3CommonDefs) => void
}

/** `a/b/c.h:42` → `c.h:42`，来源列窄，只显示文件名+行号，完整路径在 Tooltip 里。 */
function shortSource(src: string): string {
  const m = /^(.*?):(\d+)$/.exec(src)
  const path = m ? m[1] : src
  const line = m ? `:${m[2]}` : ''
  return path.split('/').pop() + line
}

export default function CommonDefsEditor({ commonDefs, onChange }: Props) {
  // 批量删除选中行（按 Tab 分开记，键 = 列表名；枚举值/字段之外都是扁平列表）
  const [sel, setSel] = useState<Record<string, string[]>>({})
  const rowSel = (key: string): TableRowSelection<any> => ({
    selectedRowKeys: sel[key] || [],
    onChange: (keys) => setSel((prev) => ({ ...prev, [key]: keys as string[] })),
  })
  /** 删掉选中行；剩下的重新编 seq，避免导出文档序号断档。
   *  seq 只在表格里能改的东西（常量/变量/配置文件）上重排；枚举/结构体没有 seq 列。 */
  const removeSelected = <T extends {}>(key: string, list: T[], patch: (next: T[]) => void) => {
    const drop = new Set(sel[key] || [])
    if (!drop.size) return
    const next = list
      .filter((_, i) => !drop.has(String(i)))
      .map((r, i) => ('seq' in (r as any) ? { ...r, seq: String(i + 1) } : r))
    patch(next)
    setSel((prev) => ({ ...prev, [key]: [] }))
  }
  /** Card extra：批量删除 + 添加。 */
  const cardExtra = (key: string, addLabel: string, onAdd: () => void, doRemove: () => void) => {
    const n = (sel[key] || []).length
    return (
      <Space size={8}>
        <Popconfirm title={`删除选中的 ${n} 行？`} disabled={!n} onConfirm={doRemove}>
          <Button size="small" danger icon={<DeleteOutlined />} disabled={!n}>
            批量删除{n ? ` (${n})` : ''}
          </Button>
        </Popconfirm>
        <Button size="small" icon={<PlusOutlined />} onClick={onAdd}>{addLabel}</Button>
      </Space>
    )
  }

  // ---- 常量 ----
  const updConst = (idx: number, field: keyof Swe3CommonConstant, val: string) => {
    const updated = [...(commonDefs.constants || [])]
    updated[idx] = { ...updated[idx], [field]: val }
    onChange({ ...commonDefs, constants: updated })
  }
  const addConst = () => onChange({
    ...commonDefs,
    constants: [...(commonDefs.constants || []), { seq: '', name: '', value: '', desc: '' }],
  })
  const delConst = (idx: number) => onChange({
    ...commonDefs,
    constants: (commonDefs.constants || []).filter((_, i) => i !== idx),
  })

  // ---- 变量 ----
  const updVar = (idx: number, field: keyof Swe3CommonVariable, val: string) => {
    const updated = [...(commonDefs.variables || [])]
    updated[idx] = { ...updated[idx], [field]: val }
    onChange({ ...commonDefs, variables: updated })
  }
  const addVar = () => onChange({
    ...commonDefs,
    variables: [...(commonDefs.variables || []),
      { seq: '', name: '', type: '', value: '', desc: '' }],
  })
  const delVar = (idx: number) => onChange({
    ...commonDefs,
    variables: (commonDefs.variables || []).filter((_, i) => i !== idx),
  })

  // ---- 枚举 ----
  const addEnum = () => onChange({
    ...commonDefs,
    enums: [...(commonDefs.enums || []), { name: '', values: [] }],
  })
  const delEnum = (idx: number) => onChange({
    ...commonDefs,
    enums: (commonDefs.enums || []).filter((_, i) => i !== idx),
  })
  const updEnumName = (idx: number, name: string) => {
    const updated = [...(commonDefs.enums || [])]
    updated[idx] = { ...updated[idx], name }
    onChange({ ...commonDefs, enums: updated })
  }
  const addEnumValue = (eIdx: number) => {
    const updated = [...(commonDefs.enums || [])]
    updated[eIdx] = {
      ...updated[eIdx],
      values: [...(updated[eIdx].values || []), { seq: '', value: '', desc: '' }],
    }
    onChange({ ...commonDefs, enums: updated })
  }
  const updEnumValue = (eIdx: number, vIdx: number, field: keyof Swe3EnumValue, val: string) => {
    const updated = [...(commonDefs.enums || [])]
    const vs = [...updated[eIdx].values]
    vs[vIdx] = { ...vs[vIdx], [field]: val }
    updated[eIdx] = { ...updated[eIdx], values: vs }
    onChange({ ...commonDefs, enums: updated })
  }
  const delEnumValue = (eIdx: number, vIdx: number) => {
    const updated = [...(commonDefs.enums || [])]
    updated[eIdx] = {
      ...updated[eIdx],
      values: updated[eIdx].values.filter((_, i) => i !== vIdx),
    }
    onChange({ ...commonDefs, enums: updated })
  }

  // ---- 结构体 ----
  const addStruct = () => onChange({
    ...commonDefs,
    structures: [...(commonDefs.structures || []),
      { name: '', declaration: '', intro: '', fields: [] }],
  })
  const delStruct = (idx: number) => onChange({
    ...commonDefs,
    structures: (commonDefs.structures || []).filter((_, i) => i !== idx),
  })
  const updStruct = (idx: number, field: keyof Swe3Structure, val: any) => {
    const updated = [...(commonDefs.structures || [])]
    updated[idx] = { ...updated[idx], [field]: val }
    onChange({ ...commonDefs, structures: updated })
  }
  const addStructField = (sIdx: number) => {
    const updated = [...(commonDefs.structures || [])]
    updated[sIdx] = {
      ...updated[sIdx],
      fields: [...(updated[sIdx].fields || []), { seq: '', name: '', type: '', desc: '' }],
    }
    onChange({ ...commonDefs, structures: updated })
  }
  const updStructField = (sIdx: number, fIdx: number, field: keyof Swe3StructField, val: string) => {
    const updated = [...(commonDefs.structures || [])]
    const fs = [...updated[sIdx].fields]
    fs[fIdx] = { ...fs[fIdx], [field]: val }
    updated[sIdx] = { ...updated[sIdx], fields: fs }
    onChange({ ...commonDefs, structures: updated })
  }
  const delStructField = (sIdx: number, fIdx: number) => {
    const updated = [...(commonDefs.structures || [])]
    updated[sIdx] = {
      ...updated[sIdx],
      fields: updated[sIdx].fields.filter((_, i) => i !== fIdx),
    }
    onChange({ ...commonDefs, structures: updated })
  }

  // ---- 配置文件 ----
  const updCfg = (idx: number, field: keyof Swe3ConfigFile, val: string) => {
    const updated = [...(commonDefs.config_files || [])]
    updated[idx] = { ...updated[idx], [field]: val }
    onChange({ ...commonDefs, config_files: updated })
  }
  const addCfg = () => onChange({
    ...commonDefs,
    config_files: [...(commonDefs.config_files || []),
      { seq: '', location: '', function: '' }],
  })
  const delCfg = (idx: number) => onChange({
    ...commonDefs,
    config_files: (commonDefs.config_files || []).filter((_, i) => i !== idx),
  })

  return (
    <Tabs
      size="small"
      items={[
        {
          key: 'const', label: `常量 (${(commonDefs.constants || []).length})`,
          children: (
            <Card size="small" extra={cardExtra('const', '添加', addConst,
              () => removeSelected('const', commonDefs.constants || [], (next) => onChange({ ...commonDefs, constants: next })))}>
              <Table rowKey={(_, i) => String(i)} size="small" pagination={false}
                rowSelection={rowSel('const')}
                dataSource={commonDefs.constants || []}
                columns={[
                  { title: '序号', dataIndex: 'seq', width: 70,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updConst(idx, 'seq', e.target.value)} /> },
                  { title: '常量名', dataIndex: 'name', width: 220,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updConst(idx, 'name', e.target.value)} /> },
                  { title: '值', dataIndex: 'value', width: 120,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updConst(idx, 'value', e.target.value)} /> },
                  { title: '说明', dataIndex: 'desc',
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updConst(idx, 'desc', e.target.value)} /> },
                  // 来源文件（识别时写入），只读；导出到第 15 章表底「路径」行
                  { title: '来源', dataIndex: 'source', width: 200,
                    render: (v: string) => v
                      ? <Tooltip title={v}><span style={{ fontFamily: 'monospace', fontSize: 12 }}>{shortSource(v)}</span></Tooltip>
                      : <Tag style={{ opacity: 0.6 }}>手工</Tag> },
                  { title: '操作', key: 'actions', width: 60,
                    render: (_: any, _r: any, idx: number) =>
                      <Popconfirm title="删除？" onConfirm={() => delConst(idx)}>
                        <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                      </Popconfirm> },
                ]}
              />
            </Card>
          ),
        },
        {
          key: 'var', label: `变量 (${(commonDefs.variables || []).length})`,
          children: (
            <Card size="small" extra={cardExtra('var', '添加', addVar,
              () => removeSelected('var', commonDefs.variables || [], (next) => onChange({ ...commonDefs, variables: next })))}>
              <Table rowKey={(_, i) => String(i)} size="small" pagination={false}
                rowSelection={rowSel('var')}
                dataSource={commonDefs.variables || []}
                columns={[
                  { title: '序号', dataIndex: 'seq', width: 70,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updVar(idx, 'seq', e.target.value)} /> },
                  { title: '变量名', dataIndex: 'name', width: 220,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updVar(idx, 'name', e.target.value)} /> },
                  // 类型/值可能是多行 C 片段（typedef struct {...} / 聚合初始化），用 TextArea
                  { title: '类型', dataIndex: 'type', width: 180,
                    render: (v: string, _r: any, idx: number) =>
                      <Input.TextArea autoSize={{ minRows: 1, maxRows: 6 }}
                        style={{ fontFamily: 'monospace', fontSize: 12 }}
                        value={v} onChange={(e) => updVar(idx, 'type', e.target.value)} /> },
                  { title: '值', dataIndex: 'value', width: 200,
                    render: (v: string, _r: any, idx: number) =>
                      <Input.TextArea autoSize={{ minRows: 1, maxRows: 8 }}
                        style={{ fontFamily: 'monospace', fontSize: 12 }}
                        value={v} onChange={(e) => updVar(idx, 'value', e.target.value)} /> },
                  { title: '说明', dataIndex: 'desc',
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updVar(idx, 'desc', e.target.value)} /> },
                  { title: '来源', dataIndex: 'source', width: 200,
                    render: (v: string) => v
                      ? <Tooltip title={v}><span style={{ fontFamily: 'monospace', fontSize: 12 }}>{shortSource(v)}</span></Tooltip>
                      : <Tag style={{ opacity: 0.6 }}>手工</Tag> },
                  { title: '操作', key: 'actions', width: 60,
                    render: (_: any, _r: any, idx: number) =>
                      <Popconfirm title="删除？" onConfirm={() => delVar(idx)}>
                        <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                      </Popconfirm> },
                ]}
              />
            </Card>
          ),
        },
        {
          key: 'enum', label: `枚举 (${(commonDefs.enums || []).length})`,
          children: (
            <Card size="small" extra={cardExtra('enum', '添加枚举', addEnum,
              () => removeSelected('enum', commonDefs.enums || [], (next) => onChange({ ...commonDefs, enums: next })))}>
              <Collapse size="small"
                items={(commonDefs.enums || []).map((enm, eIdx) => ({
                  key: String(eIdx),
                  label: (
                    <Space>
                      <Tag color="geekblue">Enum</Tag>
                      <Input size="small" style={{ width: 220 }}
                        value={enm.name}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => updEnumName(eIdx, e.target.value)} />
                      <Tag>{enm.values?.length || 0} 值</Tag>
                    </Space>
                  ),
                  extra: (
                    <Popconfirm title="删除此枚举？" onConfirm={() => delEnum(eIdx)}>
                      <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                  ),
                  children: (
                    <>
                      <Button size="small" style={{ marginBottom: 8 }}
                        icon={<PlusOutlined />} onClick={() => addEnumValue(eIdx)}>添加值</Button>
                      <Table rowKey={(_, i) => String(i)} size="small" pagination={false}
                        rowSelection={rowSel(`enum-${eIdx}`)}
                        dataSource={enm.values || []}
                        columns={[
                          { title: '序号', dataIndex: 'seq', width: 70,
                            render: (v: string, _r: any, vIdx: number) =>
                              <Input size="small" value={v} onChange={(e) => updEnumValue(eIdx, vIdx, 'seq', e.target.value)} /> },
                          { title: '枚举值', dataIndex: 'value', width: 240,
                            render: (v: string, _r: any, vIdx: number) =>
                              <Input size="small" value={v} onChange={(e) => updEnumValue(eIdx, vIdx, 'value', e.target.value)} /> },
                          { title: '说明', dataIndex: 'desc',
                            render: (v: string, _r: any, vIdx: number) =>
                              <Input size="small" value={v} onChange={(e) => updEnumValue(eIdx, vIdx, 'desc', e.target.value)} /> },
                          { title: '操作', key: 'actions', width: 60,
                            render: (_: any, _r: any, vIdx: number) =>
                              <Popconfirm title="删除？" onConfirm={() => delEnumValue(eIdx, vIdx)}>
                                <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                              </Popconfirm> },
                        ]}
                      />
                    </>
                  ),
                }))}
              />
            </Card>
          ),
        },
        {
          key: 'struct', label: `结构体 (${(commonDefs.structures || []).length})`,
          children: (
            <Card size="small" extra={cardExtra('struct', '添加结构体', addStruct,
              () => removeSelected('struct', commonDefs.structures || [], (next) => onChange({ ...commonDefs, structures: next })))}>
              <Collapse size="small"
                items={(commonDefs.structures || []).map((s, sIdx) => ({
                  key: String(sIdx),
                  label: (
                    <Space>
                      <Tag color="purple">Struct</Tag>
                      <Input size="small" style={{ width: 220 }}
                        value={s.name}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => updStruct(sIdx, 'name', e.target.value)} />
                      <Tag>{s.fields?.length || 0} 字段</Tag>
                    </Space>
                  ),
                  extra: (
                    <Popconfirm title="删除此结构体？" onConfirm={() => delStruct(sIdx)}>
                      <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                    </Popconfirm>
                  ),
                  children: (
                    <>
                      <div style={{ marginBottom: 8 }}>
                        <div style={{ fontWeight: 500 }}>结构体声明</div>
                        <Input value={s.declaration}
                          onChange={(e) => updStruct(sIdx, 'declaration', e.target.value)} />
                        <div style={{ marginTop: 6, fontWeight: 500 }}>结构体介绍</div>
                        <Input.TextArea rows={2} value={s.intro}
                          onChange={(e) => updStruct(sIdx, 'intro', e.target.value)} />
                      </div>
                      <Button size="small" style={{ marginBottom: 8 }}
                        icon={<PlusOutlined />} onClick={() => addStructField(sIdx)}>添加字段</Button>
                      <Table rowKey={(_, i) => String(i)} size="small" pagination={false}
                        rowSelection={rowSel(`struct-${sIdx}`)}
                        dataSource={s.fields || []}
                        columns={[
                          { title: '字段', dataIndex: 'name', width: 200,
                            render: (v: string, _r: any, fIdx: number) =>
                              <Input size="small" value={v} onChange={(e) => updStructField(sIdx, fIdx, 'name', e.target.value)} /> },
                          { title: '类型', dataIndex: 'type', width: 160,
                            render: (v: string, _r: any, fIdx: number) =>
                              <Input size="small" value={v} onChange={(e) => updStructField(sIdx, fIdx, 'type', e.target.value)} /> },
                          { title: '说明', dataIndex: 'desc',
                            render: (v: string, _r: any, fIdx: number) =>
                              <Input size="small" value={v} onChange={(e) => updStructField(sIdx, fIdx, 'desc', e.target.value)} /> },
                          { title: '操作', key: 'actions', width: 60,
                            render: (_: any, _r: any, fIdx: number) =>
                              <Popconfirm title="删除？" onConfirm={() => delStructField(sIdx, fIdx)}>
                                <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                              </Popconfirm> },
                        ]}
                      />
                    </>
                  ),
                }))}
              />
            </Card>
          ),
        },
        {
          key: 'cfg', label: `配置文件 (${(commonDefs.config_files || []).length})`,
          children: (
            <Card size="small" extra={cardExtra('cfg', '添加', addCfg,
              () => removeSelected('cfg', commonDefs.config_files || [], (next) => onChange({ ...commonDefs, config_files: next })))}>
              <Table rowKey={(_, i) => String(i)} size="small" pagination={false}
                rowSelection={rowSel('cfg')}
                dataSource={commonDefs.config_files || []}
                columns={[
                  { title: '序号', dataIndex: 'seq', width: 70,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updCfg(idx, 'seq', e.target.value)} /> },
                  { title: '位置', dataIndex: 'location', width: 280,
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updCfg(idx, 'location', e.target.value)} /> },
                  { title: '功能', dataIndex: 'function',
                    render: (v: string, _r: any, idx: number) =>
                      <Input size="small" value={v} onChange={(e) => updCfg(idx, 'function', e.target.value)} /> },
                  { title: '操作', key: 'actions', width: 60,
                    render: (_: any, _r: any, idx: number) =>
                      <Popconfirm title="删除？" onConfirm={() => delCfg(idx)}>
                        <Button type="link" size="small" danger icon={<DeleteOutlined />} />
                      </Popconfirm> },
                ]}
              />
            </Card>
          ),
        },
      ]}
    />
  )
}
