/**
 * 生成测试用例 — 用例预览步骤。
 *
 * 展示按当前平台配置与生成参数得到的用例，并支持按测试类型筛选预览。
 */
import { useEffect, useMemo, useState } from 'react'
import { Button, Empty, Select, Space, Table, Tag, Tooltip, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { CopyOutlined, EditOutlined } from '@ant-design/icons'
import TestCaseStepsEditModal from '../TestCaseStepsEditModal'
import type { GeneratedCase } from '../../types/casegen'

interface Props {
  platformName: string
  cases: GeneratedCase[]
  onRegenerate: () => void
  /** 用例为空时的提示文案（功能测试 / 压力测试页面分别定制） */
  emptyDescription?: string
  /** 更新单条生成用例的字段（用于编辑测试步骤 / 预期结果） */
  onUpdateCase?: (caseKey: string, patch: Partial<GeneratedCase>) => void
}

/** 各列固定宽度（px），总宽与表格横向滚动宽度一致，避免列宽随内容 / 窗口变化 */
const COLUMN_WIDTHS = {
  index: 56,
  description: 280,
  test_type: 100,
  prerequisites: 300,
  steps: 560,
  expected: 300,
  priority: 80,
} as const

const TABLE_SCROLL_X = Object.values(COLUMN_WIDTHS).reduce((total, width) => total + width, 0)

const multiLineStyle: React.CSSProperties = {
  margin: 0,
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-word',
  fontSize: 12,
  lineHeight: 1.6,
}

/** 各测试类型的标签颜色 */
const TYPE_COLORS: Record<string, string> = {
  'raw图': 'blue',
  'YUV图': 'purple',
  'ro测试': 'cyan',
  '内参测试': 'magenta',
  '自定义测试': 'orange',
  '压力测试': 'volcano',
  '稳定性测试': 'gold',
  '故障上报': 'red',
}

/** 按测试类型统计用例数（保持用例中首次出现的顺序） */
function countTypes(cases: GeneratedCase[]): Map<string, number> {
  const counts = new Map<string, number>()
  cases.forEach((item) => counts.set(item.test_type, (counts.get(item.test_type) ?? 0) + 1))
  return counts
}

/** 统计各测试类型的用例数，例如「raw图 8 · YUV图 8」 */
function countByType(cases: GeneratedCase[]): string {
  return Array.from(countTypes(cases).entries())
    .map(([type, count]) => `${type} ${count}`)
    .join(' · ')
}

export default function CasePreviewStep({
  platformName,
  cases,
  onRegenerate,
  emptyDescription = '尚未生成用例，请点击「生成用例」',
  onUpdateCase,
}: Props) {
  /** 当前选中的测试类型；为空表示不筛选（展示全部） */
  const [typeFilter, setTypeFilter] = useState<string[]>([])
  /** 正在编辑测试步骤的用例 */
  const [editingCase, setEditingCase] = useState<GeneratedCase | null>(null)
  /** 正在编辑预期结果的用例 */
  const [editingExpectedCase, setEditingExpectedCase] = useState<GeneratedCase | null>(null)

  const handleSaveSteps = (next: string) => {
    if (!editingCase || !onUpdateCase) return
    onUpdateCase(editingCase.key, { steps: next })
    setEditingCase(null)
    message.success('测试步骤已更新')
  }

  const handleSaveExpected = (next: string) => {
    if (!editingExpectedCase || !onUpdateCase) return
    onUpdateCase(editingExpectedCase.key, { expected: next })
    setEditingExpectedCase(null)
    message.success('预期结果已更新')
  }

  const columns = useMemo<ColumnsType<GeneratedCase>>(() => [
    { title: '#', key: 'index', width: COLUMN_WIDTHS.index, render: (_v, _r, index) => index + 1 },
    { title: '用例描述', dataIndex: 'description', key: 'description', width: COLUMN_WIDTHS.description },
    {
      title: '测试类型', dataIndex: 'test_type', key: 'test_type', width: COLUMN_WIDTHS.test_type,
      render: (value: string) => <Tag color={TYPE_COLORS[value] ?? 'blue'}>{value}</Tag>,
    },
    {
      title: '前置条件', dataIndex: 'prerequisites', key: 'prerequisites', width: COLUMN_WIDTHS.prerequisites,
      render: (value: string) => <pre className="case-cell-scroll" style={multiLineStyle}>{value || '-'}</pre>,
    },
    {
      title: '测试步骤', dataIndex: 'steps', key: 'steps', width: COLUMN_WIDTHS.steps,
      render: (value: string, record: GeneratedCase) => (
        <Space size={4} align="start" style={{ width: '100%' }}>
          <pre className="case-cell-scroll" style={{ ...multiLineStyle, flex: 1, minWidth: 0 }}>{value}</pre>
          {onUpdateCase && (
            <Tooltip title="编辑测试步骤">
              <Button
                type="text"
                size="small"
                icon={<EditOutlined />}
                onClick={() => setEditingCase(record)}
                style={{ fontSize: 12, padding: '0 2px', color: '#2f54eb' }}
              />
            </Tooltip>
          )}
        </Space>
      ),
    },
    {
      title: '预期结果', dataIndex: 'expected', key: 'expected', width: COLUMN_WIDTHS.expected,
      render: (value: string, record: GeneratedCase) => (
        <Space size={4} align="start" style={{ width: '100%' }}>
          <pre className="case-cell-scroll" style={{ ...multiLineStyle, flex: 1, minWidth: 0 }}>{value}</pre>
          {onUpdateCase && (
            <Tooltip title="编辑预期结果">
              <Button
                type="text"
                size="small"
                icon={<EditOutlined />}
                onClick={() => setEditingExpectedCase(record)}
                style={{ fontSize: 12, padding: '0 2px', color: '#2f54eb' }}
              />
            </Tooltip>
          )}
        </Space>
      ),
    },
    { title: '优先级', dataIndex: 'priority', key: 'priority', width: COLUMN_WIDTHS.priority },
  ], [onUpdateCase])

  const typeCounts = useMemo(() => countTypes(cases), [cases])
  const typeOptions = useMemo(
    () =>
      Array.from(typeCounts.entries()).map(([type, count]) => ({
        value: type,
        label: `${type}（${count}）`,
      })),
    [typeCounts],
  )

  // 重新生成后若原筛选类型已不存在，自动丢弃无效筛选项
  useEffect(() => {
    setTypeFilter((previous) => {
      const valid = previous.filter((type) => typeCounts.has(type))
      return valid.length === previous.length ? previous : valid
    })
  }, [typeCounts])

  const filteredCases = useMemo(() => {
    if (typeFilter.length === 0) return cases
    return cases.filter((item) => typeFilter.includes(item.test_type))
  }, [cases, typeFilter])

  const handleCopyAll = () => {
    if (filteredCases.length === 0) return
    const text = filteredCases
      .map((c, i) => {
        return [
          `${i + 1}. ${c.description}`,
          `   测试类型：${c.test_type}`,
          `   前置条件：${c.prerequisites.replace(/\n/g, '\\n')}`,
          `   步骤：${c.steps.replace(/\n/g, '\\n')}`,
          `   预期：${c.expected.replace(/\n/g, '\\n')}`,
        ].join('\n')
      })
      .join('\n\n')
    navigator.clipboard.writeText(text).then(
      () => message.success(`已复制 ${filteredCases.length} 条用例到剪贴板`),
      () => message.error('复制失败'),
    )
  }

  return (
    <div>
      {cases.length === 0 ? (
        <Empty description={emptyDescription} style={{ padding: '32px 0' }} />
      ) : (
        <>
          <div style={{ marginBottom: 12, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
            <div>
              <strong>{platformName}</strong>
              <span style={{ marginLeft: 8, color: '#666' }}>
                共 {cases.length} 条测试用例（{countByType(cases)}）
              </span>
              {typeFilter.length > 0 && (
                <span style={{ marginLeft: 8, color: '#1677ff' }}>
                  当前筛选 {filteredCases.length} 条
                </span>
              )}
            </div>
            <Space wrap>
              <Select
                mode="multiple"
                allowClear
                size="small"
                style={{ minWidth: 200, maxWidth: 340 }}
                placeholder="按测试类型筛选"
                value={typeFilter}
                onChange={setTypeFilter}
                options={typeOptions}
                maxTagCount="responsive"
              />
              <Tooltip title="重新生成用例">
                <Button onClick={onRegenerate}>重新生成</Button>
              </Tooltip>
              <Tooltip
                title={
                  typeFilter.length > 0
                    ? '复制当前筛选的用例文本'
                    : '复制所有用例文本'
                }
              >
                <Button icon={<CopyOutlined />} onClick={handleCopyAll}>复制</Button>
              </Tooltip>
            </Space>
          </div>
          {filteredCases.length === 0 ? (
            <Empty description="当前筛选条件下没有用例" style={{ padding: '24px 0' }} />
          ) : (
            <Table
              size="small"
              bordered
              rowKey="key"
              columns={columns}
              dataSource={filteredCases}
              pagination={false}
              tableLayout="fixed"
              scroll={{ x: TABLE_SCROLL_X }}
            />
          )}
        </>
      )}

      <TestCaseStepsEditModal
        open={!!editingCase}
        title={editingCase ? `编辑测试步骤 - ${editingCase.description}` : undefined}
        value={editingCase?.steps || ''}
        onCancel={() => setEditingCase(null)}
        onSave={handleSaveSteps}
      />

      <TestCaseStepsEditModal
        open={!!editingExpectedCase}
        title={editingExpectedCase ? `编辑预期结果 - ${editingExpectedCase.description}` : undefined}
        hint="每行一条预期结果；可使用「执行命令无报错」「帧率稳定在 30fps 左右」等可判定的描述。"
        value={editingExpectedCase?.expected || ''}
        placeholder={'例如：\n1、执行命令无报错，可生成.raw文件\n2、raw可正常查看，无异常\n3、帧率稳定在 30fps 左右'}
        monospace={false}
        onCancel={() => setEditingExpectedCase(null)}
        onSave={handleSaveExpected}
      />
    </div>
  )
}
