/**
 * 说明书页面
 *
 * 一个页面承载多个条目（YUV 抓图、测试步骤编写规则、热插拔自动化、日志草稿箱），后续新增条目
 * 只需在 ENTRY_ITEMS 里追加一项，条目内容放到 components/manual/ 下。
 */
import { Card, Tabs, Typography } from 'antd'
import YuvCaptureManual from '../components/manual/YuvCaptureManual'
import HotplugAutomationManual from '../components/manual/HotplugAutomationManual'
import LogDraftBoxManual from '../components/manual/LogDraftBoxManual'
import { TestStepRulesContent } from '../components/TestStepRulesModal'

const { Title, Paragraph, Text } = Typography

const ENTRY_ITEMS = [
  { key: 'yuv', label: 'YUV 抓图', children: <YuvCaptureManual /> },
  {
    key: 'step-rules',
    label: '测试步骤编写',
    children: <TestStepRulesContent />,
  },
  {
    key: 'hotplug',
    label: '热插拔自动化',
    children: <HotplugAutomationManual />,
  },
  {
    key: 'log-draft',
    label: '日志草稿箱',
    children: <LogDraftBoxManual />,
  },
]

export default function ManualPage() {
  return (
    <div style={{ maxWidth: 1180 }}>
      <Title level={4} style={{ margin: '0 0 12px' }}>说明书</Title>

      <Card size="small" styles={{ body: { padding: '4px 12px 12px' } }}>
        <Tabs items={ENTRY_ITEMS} />
      </Card>


    </div>
  )
}
