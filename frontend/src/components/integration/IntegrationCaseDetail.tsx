/**
 * 集成测试用例详情面板：运行 / 清除，并展示集成源文件与用例文件状态。
 *
 * 报告生成功能暂不提供，这里只展示 run.sh 执行后写入用例摘要的
 * gtest 数量与覆盖率百分比，深入明细可在「集成测试执行」的日志抽屉查看。
 */
import {
  Alert,
  Button,
  Card,
  Col,
  Collapse,
  Descriptions,
  Input,
  Popconfirm,
  Row,
  Space,
  Tag,
  Typography,
} from 'antd'
import {
  DeleteOutlined,
  PlayCircleOutlined,
} from '@ant-design/icons'
import { caseStatusTag, hasNoTestCases } from '../unittest/UnitCaseTree'
import type { UnitTestCaseInfo } from '../../types/unitRun'

const { Text, Title } = Typography

function formatTime(value: string | null | undefined): string {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN')
}

interface IntegrationCaseDetailProps {
  caseInfo: UnitTestCaseInfo
  runLoading: boolean
  clearLoading: boolean
  extraIncludes: string
  extraDefines: string
  onExtraIncludesChange: (value: string) => void
  onExtraDefinesChange: (value: string) => void
  onRun: () => void
  onClear: () => void
}

export function IntegrationCaseDetail({
  caseInfo,
  runLoading,
  clearLoading,
  extraIncludes,
  extraDefines,
  onExtraIncludesChange,
  onExtraDefinesChange,
  onRun,
  onClear,
}: IntegrationCaseDetailProps) {
  const summary = caseInfo.summary

  return (
    <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
      <div>
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'flex-start',
            gap: 12,
            flexWrap: 'wrap',
          }}
        >
          <Space direction="vertical" size={2}>
            <Space size={8} wrap>
              <Title level={4} style={{ margin: 0 }}>{caseInfo.label}</Title>
              {caseInfo.number ? <Tag color="blue">{caseInfo.number}</Tag> : null}
              {caseStatusTag(caseInfo)}
            </Space>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {caseInfo.category || '-'} / {caseInfo.device || '-'}
            </Text>
            <Text type="secondary" copyable={{ text: caseInfo.directory }} style={{ fontSize: 12 }}>
              {caseInfo.directory}
            </Text>
          </Space>

          <Space wrap>
            <Button
              type="primary"
              icon={<PlayCircleOutlined />}
              loading={runLoading}
              disabled={!caseInfo.has_script || clearLoading}
              onClick={onRun}
            >
              运行
            </Button>
            <Popconfirm
              title="清除构建与报告产物？"
              description="将删除该集成测试用例的 build/ 与 doc/ 目录，用例代码与 mirror 不受影响。"
              okText="清除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={onClear}
            >
              <Button danger icon={<DeleteOutlined />} loading={clearLoading} disabled={runLoading}>
                清除
              </Button>
            </Popconfirm>
          </Space>
        </div>

        {!caseInfo.has_script ? (
          <Alert
            style={{ marginTop: 12 }}
            type="warning"
            showIcon
            message="该用例目录缺少 run.sh"
            description="无法执行运行 / 清除脚本，请确认该目录由「集成测试用例 → 生成测试目录」生成。"
          />
        ) : null}
        {caseInfo.has_script && hasNoTestCases(caseInfo) ? (
          <Alert
            style={{ marginTop: 12 }}
            type="warning"
            showIcon
            message="集成测试代码仍为空"
            description="test_*.cpp 还是空占位，运行只会验证编译链路与工具链，不会执行测试断言；点击运行时会再次确认。"
          />
        ) : null}
      </div>

      <Collapse
        size="small"
        items={[{
          key: 'build-args',
          label: '构建参数（可选，执行 run.sh 时传入 EXTRA_INCLUDES / EXTRA_DEFINES）',
          children: (
            <Space direction="vertical" size="small" style={{ display: 'flex' }}>
              <Row gutter={[8, 8]}>
                <Col xs={24} md={12}>
                  <Input
                    value={extraIncludes}
                    placeholder="-I/path/to/sdk/include"
                    addonBefore="EXTRA_INCLUDES"
                    allowClear
                    onChange={event => onExtraIncludesChange(event.target.value)}
                  />
                </Col>
                <Col xs={24} md={12}>
                  <Input
                    value={extraDefines}
                    placeholder="-DINTEGRATION_TEST_FAKE=1"
                    addonBefore="EXTRA_DEFINES"
                    allowClear
                    onChange={event => onExtraDefinesChange(event.target.value)}
                  />
                </Col>
              </Row>
              <Text type="secondary" style={{ fontSize: 12 }}>
                项目特有的头文件路径 / 宏可通过这里传入，无需修改生成的 Makefile；多个参数用空格分隔。
              </Text>
            </Space>
          ),
        }]}
        style={{ marginBottom: 4 }}
      />

      <Descriptions size="small" bordered column={2} style={{ marginTop: 4 }}>
        <Descriptions.Item label="集成源文件">
          {caseInfo.source_files.length ? (
            <Space size={[4, 4]} wrap>
              {caseInfo.source_files.slice(0, 8).map(name => (
                <Tag key={name}>{name}</Tag>
              ))}
              {caseInfo.source_files.length > 8 ? (
                <Tag>+{caseInfo.source_files.length - 8}</Tag>
              ) : null}
            </Space>
          ) : (
            <Text type="secondary">mirror/ 中没有文件</Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="用例文件">
          {caseInfo.test_files.length ? (
            <Space size={[6, 4]} wrap>
              {caseInfo.test_files.map(file => (
                <Tag key={file.name} color={file.is_empty ? 'gold' : 'blue'}>
                  {file.name}
                  {file.is_empty ? '（空）' : file.lines >= 0 ? `（${file.lines} 行）` : ''}
                </Tag>
              ))}
            </Space>
          ) : (
            <Text type="secondary">暂无 test_*.cpp（AI 尚未补充用例代码）</Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="测试目录">
          <Text code style={{ fontSize: 12 }}>{caseInfo.relative_directory}</Text>
        </Descriptions.Item>
        <Descriptions.Item label="产物目录">
          <Text code copyable={{ text: caseInfo.doc_directory }} style={{ fontSize: 12 }}>
            doc/
          </Text>
        </Descriptions.Item>
        <Descriptions.Item label="最近运行">
          {formatTime(summary.generated_at)}
        </Descriptions.Item>
        <Descriptions.Item label="运行结果">
          <Space size={[4, 4]} wrap>
            <Tag color="green">通过 {summary.passed}</Tag>
            {summary.failed > 0 ? <Tag color="red">失败 {summary.failed}</Tag> : <Tag>失败 0</Tag>}
            {summary.skipped > 0 ? <Tag color="orange">跳过 {summary.skipped}</Tag> : null}
          </Space>
        </Descriptions.Item>
        <Descriptions.Item label="覆盖率" span={2}>
          <Space size={[4, 4]} wrap>
            <Tag color="blue">行 {summary.lines_pct == null ? '-' : `${summary.lines_pct}%`}</Tag>
            <Tag color="geekblue">
              函数 {summary.functions_pct == null ? '-' : `${summary.functions_pct}%`}
            </Tag>
            <Tag color="purple">
              分支 {summary.branches_pct == null ? '-' : `${summary.branches_pct}%`}
            </Tag>
          </Space>
        </Descriptions.Item>
      </Descriptions>

      {!summary.has_report ? (
        <Card size="small">
          <Text type="secondary">
            doc/ 目录暂无运行产物。点击「运行」执行 run.sh 后会生成
            doc/test_results.xml、coverage_summary.txt 与 coverage/html。
          </Text>
        </Card>
      ) : null}
    </Space>
  )
}
