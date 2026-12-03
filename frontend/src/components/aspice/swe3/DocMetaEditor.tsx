/**
 * SWE.3 文档版本管理编辑器（封面版本号 / 公司名 / 修订人 / 历史记录 / 正式审批）。
 *
 * 落盘位置：aspice.swe3.doc_meta / aspice.swe3.history / aspice.swe3.reviews
 * 后端 arch_generator_swe3_v3._fill_history_and_reviews 优先读这里，
 * 留空则回落 project.meta，与 SWE.2 的 _build_swe2_context 同一口径。
 */
import { Button, Form, Input, Space, Table, Tag } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import type { Swe3DocMeta, Swe3HistoryRow, Swe3ReviewRow } from '../../../types/aspice'

interface Props {
  meta: Swe3DocMeta
  history: Swe3HistoryRow[]
  reviews: Swe3ReviewRow[]
  onChange: (next: { meta: Swe3DocMeta; history: Swe3HistoryRow[]; reviews: Swe3ReviewRow[] }) => void
}

const EMPTY_HISTORY: Swe3HistoryRow = { date: '', version: '', author: '', change: '' }
const EMPTY_REVIEW: Swe3ReviewRow = { version: '', date: '', reviewer: '', approver: '', opinion: '' }

export default function DocMetaEditor({ meta, history, reviews, onChange }: Props) {
  const patchMeta = (p: Partial<Swe3DocMeta>) => onChange({ meta: { ...meta, ...p }, history, reviews })

  const setHistoryCell = (i: number, key: keyof Swe3HistoryRow, v: string) => {
    const next = history.map((row, idx) => (idx === i ? { ...row, [key]: v } : row))
    onChange({ meta, history: next, reviews })
  }
  const setReviewCell = (i: number, key: keyof Swe3ReviewRow, v: string) => {
    const next = reviews.map((row, idx) => (idx === i ? { ...row, [key]: v } : row))
    onChange({ meta, history, reviews: next })
  }

  const filledCount =
    (meta.version?.trim() ? 1 : 0)
    + (meta.company?.trim() ? 1 : 0)
    + (meta.modifier?.trim() ? 1 : 0)

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Space>
        <Tag color={filledCount ? 'green' : 'default'}>
          {filledCount ? `已覆盖 ${filledCount}/3` : '全走默认（project.meta）'}
        </Tag>
        <span style={{ color: '#888', fontSize: 12 }}>
          留空即用项目创建向导里的 doc_version / company / modifier。
        </span>
      </Space>

      <Form layout="vertical" size="small" style={{ maxWidth: 640 }}>
        <Form.Item label="文档版本号" help="封面「版本号：XXX」，历史记录里留空的版本号也用它兜底。例如 V1.0 / V2.3。">
          <Input placeholder="V1.0" value={meta.version || ''}
            onChange={(e) => patchMeta({ version: e.target.value })} allowClear />
        </Form.Item>
        <Form.Item label="文档归属公司" help="封面落款。留空则用项目元信息里的公司名。">
          <Input placeholder="中科创达软件股份有限公司" value={meta.company || ''}
            onChange={(e) => patchMeta({ company: e.target.value })} allowClear />
        </Form.Item>
        <Form.Item label="修订人" help="历史记录里留空的作者用它兜底。">
          <Input placeholder="" value={meta.modifier || ''}
            onChange={(e) => patchMeta({ modifier: e.target.value })} allowClear />
        </Form.Item>
      </Form>

      <div>
        <div style={{ marginBottom: 6, fontWeight: 500 }}>历史记录（封面后「历史记录」表）</div>
        <Table size="small" pagination={false} dataSource={history.map((r, i) => ({ ...r, _i: i }))}
          rowKey="_i" locale={{ emptyText: '未填，将自动生成一行「初版」' }}>
          <Table.Column title="日期" dataIndex="date" width={120}
            render={(v: string, _r, i) => (
              <Input size="small" placeholder="2026/12/01" value={v}
                onChange={(e) => setHistoryCell(i, 'date', e.target.value)} />)} />
          <Table.Column title="版本号" dataIndex="version" width={100}
            render={(v: string, _r, i) => (
              <Input size="small" placeholder={meta.version || 'V1.0'} value={v}
                onChange={(e) => setHistoryCell(i, 'version', e.target.value)} />)} />
          <Table.Column title="作者" dataIndex="author" width={100}
            render={(v: string, _r, i) => (
              <Input size="small" value={v}
                onChange={(e) => setHistoryCell(i, 'author', e.target.value)} />)} />
          <Table.Column title="修改内容" dataIndex="change"
            render={(v: string, _r, i) => (
              <Input size="small" value={v}
                onChange={(e) => setHistoryCell(i, 'change', e.target.value)} />)} />
          <Table.Column width={56} render={(_v, _r, i) => (
            <Button type="text" size="small" danger icon={<DeleteOutlined />}
              onClick={() => onChange({
                meta, history: history.filter((_, idx) => idx !== i), reviews,
              })} />)} />
        </Table>
        <Button size="small" type="dashed" icon={<PlusOutlined />} style={{ marginTop: 8 }}
          onClick={() => onChange({ meta, history: [...history, { ...EMPTY_HISTORY }], reviews })}>
          添加一行
        </Button>
      </div>

      <div>
        <div style={{ marginBottom: 6, fontWeight: 500 }}>正式审批（「正式审批」表）</div>
        <Table size="small" pagination={false} dataSource={reviews.map((r, i) => ({ ...r, _i: i }))}
          rowKey="_i" scroll={{ x: 640 }}>
          <Table.Column title="版本号" dataIndex="version" width={100}
            render={(v: string, _r, i) => (
              <Input size="small" placeholder={meta.version || 'V1.0'} value={v}
                onChange={(e) => setReviewCell(i, 'version', e.target.value)} />)} />
          <Table.Column title="评审日期" dataIndex="date" width={120}
            render={(v: string, _r, i) => (
              <Input size="small" value={v}
                onChange={(e) => setReviewCell(i, 'date', e.target.value)} />)} />
          <Table.Column title="评审人" dataIndex="reviewer" width={100}
            render={(v: string, _r, i) => (
              <Input size="small" value={v}
                onChange={(e) => setReviewCell(i, 'reviewer', e.target.value)} />)} />
          <Table.Column title="审批人" dataIndex="approver" width={100}
            render={(v: string, _r, i) => (
              <Input size="small" value={v}
                onChange={(e) => setReviewCell(i, 'approver', e.target.value)} />)} />
          <Table.Column title="评审意见" dataIndex="opinion"
            render={(v: string, _r, i) => (
              <Input size="small" value={v}
                onChange={(e) => setReviewCell(i, 'opinion', e.target.value)} />)} />
          <Table.Column width={56} render={(_v, _r, i) => (
            <Button type="text" size="small" danger icon={<DeleteOutlined />}
              onClick={() => onChange({
                meta, history, reviews: reviews.filter((_, idx) => idx !== i),
              })} />)} />
        </Table>
        <Button size="small" type="dashed" icon={<PlusOutlined />} style={{ marginTop: 8 }}
          onClick={() => onChange({ meta, history, reviews: [...reviews, { ...EMPTY_REVIEW }] })}>
          添加一行
        </Button>
      </div>
    </Space>
  )
}
