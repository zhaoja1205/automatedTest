/**
 * 说明书页面
 *
 * 一个页面承载多个条目（目前只有 YUV 抓图），后续新增条目
 * 只需在 ENTRY_ITEMS 里追加一项，条目内容放到 components/manual/ 下。
 */
import { Card, Tabs, Typography } from 'antd'
import YuvCaptureManual from '../components/manual/YuvCaptureManual'

const { Title, Paragraph, Text } = Typography

const ENTRY_ITEMS = [
  { key: 'yuv', label: 'YUV 抓图', children: <YuvCaptureManual /> },
]

export default function ManualPage() {
  return (
    <div style={{ maxWidth: 1180 }}>
      <Title level={4} style={{ margin: '0 0 12px' }}>说明书</Title>

      <Card size="small" styles={{ body: { padding: '4px 12px 12px' } }}>
        <Tabs items={ENTRY_ITEMS} />
      </Card>

      <Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8, marginBottom: 0 }}>
        条目内容与代码同步维护：YUV 条目对应
        <Text code>backend/app/core/yuv2img.py</Text>
        与 <Text code>backend/app/core/executor_adapter.py</Text>。
      </Paragraph>
    </div>
  )
}
