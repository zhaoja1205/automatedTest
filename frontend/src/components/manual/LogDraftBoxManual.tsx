/**
 * 说明书条目：日志草稿箱
 *
 * 只保留使用场景、功能入口与恢复日志的操作步骤。
 */
import { Card, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'

const { Paragraph, Text } = Typography

/* ---------------- 样式小工具 ---------------- */

const CARD_STYLE = { marginBottom: 12, border: '1px solid #dfe1e6' } as const

function Section({ id, title, extra, children }: {
  id: string
  title: string
  extra?: string
  children: React.ReactNode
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

/* ---------------- 功能表 ---------------- */

interface FeatureRow {
  key: string
  action: string
  description: string
}

const FEATURE_ROWS: FeatureRow[] = [
  {
    key: 'save',
    action: '保存当前执行日志',
    description: '把当前工作簿所有用例的日志全文、执行状态、实际结果、AI 判定与证据、运行日志打包保存为一份草稿。',
  },
  {
    key: 'auto',
    action: '执行结束自动保存',
    description: '执行结束或停止时自动保存草稿，默认开启；自动草稿只保留最近 10 份，手动保存的草稿不会被自动清理。',
  },
  {
    key: 'view',
    action: '查看',
    description: '按用例展开查看各终端日志与运行日志，支持复制全部或导出 txt。',
  },
  {
    key: 'export',
    action: '导出',
    description: '把草稿导出为 txt 文件（执行日志_草稿名.txt），便于归档或换机器保存。',
  },
  {
    key: 'import',
    action: '导入日志',
    description: '从之前导出的 txt 重新导入为草稿（支持 .txt / .log / .text），用于清理浏览器数据后找回日志。',
  },
  {
    key: 'restore',
    action: '恢复',
    description: '把草稿日志写回用例并同步到后端会话，可再次随结果下载。',
  },
  {
    key: 'manage',
    action: '重命名 / 删除',
    description: '修改草稿名称或删除草稿；删除后无法恢复。',
  },
]

const FEATURE_COLUMNS: ColumnsType<FeatureRow> = [
  {
    title: '功能',
    dataIndex: 'action',
    width: 170,
    render: (v: string) => <Tag color="blue">{v}</Tag>,
  },
  { title: '说明', dataIndex: 'description' },
]

export default function LogDraftBoxManual() {
  return (
    <div>
      <Section id="overview" title="为什么需要草稿箱" extra="下载结果前的日志备份">
        <Paragraph style={{ marginBottom: 0 }}>
          下载测试结果时，备注列中的执行日志会被渲染成图片，图片形式的日志无法再复制或保存文本；
          重启浏览器后在线日志也会丢失。日志草稿箱把每条用例的日志全文、
          执行状态与运行日志另存到浏览器本地，可随时查看、导出，或在重新上传用例后一键恢复。
        </Paragraph>
      </Section>

      <Section id="entry" title="入口与功能" extra="测试执行工具栏 → 日志草稿箱">
        <Paragraph style={{ marginBottom: 8 }}>
          在「测试执行」工具栏点击 <Text strong>「日志草稿箱」</Text> 按钮，右侧弹出草稿箱抽屉；
          按钮右上角的徽标显示当前已保存的草稿数量。草稿列表中的每份草稿会显示名称、
          <Tag color="blue">自动</Tag>/<Tag color="green">手动</Tag>
          标签、更新时间、用例数、终端数与日志大小。
        </Paragraph>
        <Table<FeatureRow>
          size="small"
          pagination={false}
          rowKey="key"
          columns={FEATURE_COLUMNS}
          dataSource={FEATURE_ROWS}
        />
      </Section>

      <Section id="restore" title="恢复日志到用例" extra="先重新上传用例文件">
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>① 点击「恢复」。</Text>
          在草稿箱列表中点击目标草稿的「恢复」按钮。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>② 重新上传对应的用例文件。</Text>
          在弹出的窗口中上传与该草稿对应的测试用例文件（<Text code>.xlsx</Text>）。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          <Text strong>③ 按匹配规则写回。</Text>
          系统按下方「匹配规则」逐级匹配后，把日志、实际结果与判定写回对应用例，
          并同步到后端会话。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          <Text strong>④ 查看或再次下载。</Text>
          恢复后可在「实际结果」栏查看日志，或再次点击「下载结果」随结果一并导出。
        </Paragraph>
      </Section>

      <Section id="match" title="匹配规则" extra="逐级回退，唯一命中才写回">
        <Paragraph style={{ marginBottom: 6 }}>
          恢复时按以下顺序逐级匹配，<Text strong>某一级命中即停止并写回</Text>；
          若该级没有命中，则继续下一级。各级都未命中时不恢复该条，计入「未匹配」，
          避免日志写到错误的行。
        </Paragraph>
        <ol style={{ margin: '0 0 8px', paddingLeft: 22, lineHeight: 1.9 }}>
          <li>
            <Text strong>用例标识精确匹配（case_key）</Text>：草稿与新用例的
            <Text code>case_key</Text> 完全一致时直接命中。case_key 形如
            <Text code>工作表:行号:用例ID</Text>，新上传文件的 case_key 未变化时最可靠。
          </li>
          <li>
            <Text strong>用例 ID 唯一匹配（case_id）</Text>：case_key 不一致（如重新上传后
            行号变化）或旧版草稿没有 case_key 时，按 <Text code>case_id</Text> 精确匹配；
            当前用例中该 ID 只有一条时命中。
          </li>
          <li>
            <Text strong>来源工作表</Text>：同一 case_id 出现在多个 Sheet 时，
            用草稿 case_key 中的工作表名筛选，命中该工作表的对应用例
            （同一工作表内 ID 重复时取第一条）。
          </li>
          <li>
            <Text strong>用例描述唯一</Text>：仍有多条候选时，用草稿记录的用例描述
            （去除首尾空白后完全相等）筛选，只剩一条时命中。
          </li>
          <li>
            <Text strong>执行状态唯一</Text>：描述也相同时（多为旧数据），
            用草稿记录的执行状态（忽略大小写）筛选，只剩一条时命中。
          </li>
          <li>
            <Text strong>无法唯一确定则不恢复</Text>：以上各级均无法唯一命中时跳过该条，
            恢复结果会提示「未匹配」数量，需核对并重新上传对应的用例文件。
          </li>
        </ol>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          恢复弹窗中的「当前可匹配 N 条」即按上述规则预先算出的可匹配数量。
          前端先写回当前页面用例并提交后端会话；后端用同样规则再匹配一次，
          若提示「后端会话仅匹配 N 条」，说明这些日志未同步到后端，不会进入下载结果。
        </Paragraph>
      </Section>

      <Section id="notes" title="注意事项" extra="当前实现的边界">
        <Paragraph style={{ marginBottom: 6 }}>
          1. 匹配按「匹配规则」逐级进行，<Text strong>无法唯一确定的用例不会写回</Text>。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          2. 若当前表格已加载相同用例，可在恢复弹窗中选择
          <Text strong>「直接恢复到当前用例」</Text>，无需重新上传。
        </Paragraph>
        <Paragraph style={{ marginBottom: 6 }}>
          3. 草稿只保存在<Text strong>当前浏览器本地</Text>，不会随会话保留；
          清理浏览器数据或换机器前，重要日志请及时「导出」备份。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          4. 当工作区配置为文字模式输出日志时，下载结果会直接保留文本，无需再依赖草稿箱。
        </Paragraph>
      </Section>
    </div>
  )
}
