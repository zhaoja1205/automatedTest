/**
 * 说明书条目：热插拔自动化
 *
 * 用 I2C 上下电替代人工拔插模组，演示「起流 → 下电 → 上电」的自动化步骤。
 * 示例步骤按当前 CommandParser 规则编写，可直接在条目内预览下发命令。
 */
import type { ColumnsType } from 'antd/es/table'
import { Alert, Card, Table, Tag, Typography } from 'antd'
import type { ReactNode } from 'react'
import StepCommandPreview from '../StepCommandPreview'

const { Paragraph, Text } = Typography

const CARD_STYLE = { marginBottom: 12, border: '1px solid #dfe1e6' } as const

/* ---------------- 样式小工具 ---------------- */

function Code({ children }: { children: string }) {
  return (
    <pre
      style={{
        margin: '8px 0 0',
        padding: '10px 12px',
        background: '#f6f8fa',
        border: '1px solid #e4e7ea',
        borderRadius: 4,
        fontSize: 12,
        lineHeight: 1.7,
        overflowX: 'auto',
        whiteSpace: 'pre',
      }}
    >
      {children}
    </pre>
  )
}

function Section({ id, title, extra, children }: {
  id: string
  title: string
  extra?: string
  children: ReactNode
}) {
  return (
    <Card
      id={id}
      size="small"
      title={<span style={{ fontSize: 15, fontWeight: 600 }}>{title}</span>}
      extra={extra ? <Text type="secondary" style={{ fontSize: 12 }}>{extra}</Text> : null}
      style={CARD_STYLE}
      styles={{ body: { padding: '12px 16px' } }}
    >
      {children}
    </Card>
  )
}

/* ---------------- 示例步骤 ---------------- */

const HOTPLUG_STEPS = `1、输入命令：./nvsipl_camera -c MIXGROUP_PREDEV_30FPS_MAX96724_CPHY_x4_AUTH_ON -m "0x1 0 0 0" -12s --nito ./Normal/ -a
2、输入gc 0 等待5s
3、终端B执行 ./i2cmastercmd -d /dev/i2c12 -a 0x70 -o 0x1 -w 0x20 ，下电 等待5s模组稳定
4、终端B执行 ./i2cmastercmd -d /dev/i2c12 -a 0x70 -o 0x1 -w 0x2f ，上电 等待5s模组稳定`

const HOTPLUG_SOAK_STEPS = `1、输入命令：./nvsipl_camera -c MIXGROUP_PREDEV_30FPS_MAX96724_CPHY_x4_AUTH_ON -m "0x1 0 0 0" -R -1 -2 -s --nito ./Normal/ -Z
2、输入gc 0
3、等待5s
4、终端B：执行命令：./i2cmastercmd -d /dev/i2c12 -a 0x70 -o 0x1 -w 0x20
5、等待5s
6、终端B：执行命令：./i2cmastercmd -d /dev/i2c12 -a 0x70 -o 0x1 -w 0x2f
7、等待5s
8、重复4-7步骤，100次
9、终端A：输入 q`

interface StepRow {
  key: string
  step: string
  terminal: string
  action: string
  command: string
}

const STEP_ROWS: StepRow[] = [
  {
    key: '1',
    step: '1',
    terminal: '终端A',
    action: '起流',
    command: './nvsipl_camera -c MIXGROUP_PREDEV_30FPS_MAX96724_CPHY_x4_AUTH_ON -m "0x1 0 0 0" -12s --nito ./Normal/ -a',
  },
  {
    key: '2',
    step: '2',
    terminal: '终端A',
    action: 'nvsipl 交互输入，随后等待 5s',
    command: 'gc 0',
  },
  {
    key: '3',
    step: '3',
    terminal: '终端B',
    action: '模组下电，等待 5s 稳定',
    command: './i2cmastercmd -d /dev/i2c12 -a 0x70 -o 0x1 -w 0x20',
  },
  {
    key: '4',
    step: '4',
    terminal: '终端B',
    action: '模组上电，等待 5s 稳定',
    command: './i2cmastercmd -d /dev/i2c12 -a 0x70 -o 0x1 -w 0x2f',
  },
]

const STEP_COLUMNS: ColumnsType<StepRow> = [
  { title: '步骤', dataIndex: 'step', width: 60 },
  {
    title: '终端',
    dataIndex: 'terminal',
    width: 90,
    render: (v: string) => <Tag color={v === '终端B' ? 'purple' : 'blue'}>{v}</Tag>,
  },
  { title: '动作与等待', dataIndex: 'action', width: 240 },
  {
    title: '实际下发命令',
    dataIndex: 'command',
    render: (v: string) => (
      <Text code style={{ fontSize: 12, whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>
        {v}
      </Text>
    ),
  },
]

export default function HotplugAutomationManual() {
  return (
    <div>
      <Section id="overview" title="方案说明" extra="I2C 上下电替代人工拔插">
        <Paragraph style={{ marginBottom: 6 }}>
          热插拔测试不一定要人工拔插线缆：如果模组供电可以由板端 I2C 控制，就可以把
          <Text strong>「下电 → 等待稳定 → 上电 → 等待恢复」</Text>
          写成用例步骤，和起流命令放在同一条用例中自动执行。
        </Paragraph>
        <Paragraph style={{ marginBottom: 8 }}>
          本方案的执行方式为：<Text strong>终端A</Text> 运行 nvsipl_camera 起流，
          <Text strong>终端B</Text> 在链路运行期间通过 i2cmastercmd 写寄存器控制模组供电，
          模拟模组被拔出后重新插入。所有等待都由用例步骤自动完成，无需人工操作。
        </Paragraph>

      </Section>

      <Section id="steps" title="示例步骤" extra="终端A 起流，终端B 上下电">
        <Code>{HOTPLUG_STEPS}</Code>
        <StepCommandPreview steps={HOTPLUG_STEPS} />
        <Paragraph style={{ margin: '4px 0 8px' }}>
          解析后的执行顺序如下。终端B 的每一步都写了终端标签，因此上下电命令不会发到正在起流的终端A。
        </Paragraph>
        <Table<StepRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={STEP_COLUMNS}
          dataSource={STEP_ROWS}
        />
        <Paragraph type="secondary" style={{ margin: '8px 0 0', fontSize: 12 }}>
          等待写在命令同一行时（如 <Text code>，下电 等待5s模组稳定</Text>），系统会在该命令执行完成后
          再等待 5 秒；说明文字不会作为命令下发。
        </Paragraph>
      </Section>

      <Section id="soak" title="循环热插拔（可选）" extra="重复上下电做自动化浸泡">
        <Paragraph style={{ marginBottom: 6 }}>
          需要连续验证多次热插拔时，在上下电步骤后追加一条重复指令即可。下面的示例让起流保持运行，
          自动重复「下电 → 等待 → 上电 → 等待」100 轮：
        </Paragraph>
        <Code>{HOTPLUG_SOAK_STEPS}</Code>
        <StepCommandPreview steps={HOTPLUG_SOAK_STEPS} />
        <Paragraph style={{ margin: '8px 0 0', fontSize: 13, lineHeight: 1.8 }}>
          · <Text code>重复4-7步骤，100次</Text> 表示从第 4 步执行到该指令之前（即第 4~7 步），
          总共 100 轮；重复范围必须指向重复指令之前的步骤。
        </Paragraph>
      </Section>

      <Section id="notes" title="注意事项" extra="执行前核对">
        <Paragraph style={{ marginBottom: 6 }}>
          1. I2C 总线号（<Text code>-d /dev/i2c12</Text>）、器件地址（<Text code>-a 0x70</Text>）、
          寄存器（<Text code>-o 0x1</Text>）与上下电值（<Text code>0x20</Text> / <Text code>0x2f</Text>）
          根据实际情况填写。
        </Paragraph>
      </Section>
    </div>
  )
}
