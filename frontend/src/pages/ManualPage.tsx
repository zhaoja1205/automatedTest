/**
 * 说明书页面
 *
 * 一个页面承载多个条目（YUV 抓图、测试步骤编写规则、日志草稿箱），后续新增条目
 * 只需在 ENTRY_ITEMS 里追加一项，条目内容放到 components/manual/ 下。
 */
import { Card, Tabs, Typography } from 'antd'
import YuvCaptureManual from '../components/manual/YuvCaptureManual'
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

      <Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8, marginBottom: 0 }}>
        条目内容与代码同步维护：YUV 条目对应
        <Text code>backend/app/core/yuv2img.py</Text>
        与 <Text code>backend/app/core/executor_adapter.py</Text>；
        「测试步骤编写」条目与用例页的「测试步骤编写规则」弹窗共用同一组件，内容自动保持一致；
        「日志草稿箱」条目对应 <Text code>frontend/src/utils/executionDraft.ts</Text>
        与 <Text code>frontend/src/components/ExecutionDraftBox.tsx</Text>。
      </Paragraph>
    </div>
  )
}
