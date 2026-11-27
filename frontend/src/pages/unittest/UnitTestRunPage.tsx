/**
 * 单元测试执行 — 规划中的页面。
 *
 * 后续在「单元测试用例」向导生成测试目录后，由本页面选择测试目录、
 * 编译并运行 gtest 用例、收集结果与覆盖率报告。
 * 当前仅作入口占位，展示规划中的能力。
 */
import { Button, Card, Divider, Space, Tag, Typography } from 'antd'
import {
  ExperimentOutlined,
  PlayCircleOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'

const { Title, Paragraph, Text } = Typography

/** 规划中的能力清单 */
const PLANNED_FEATURES = [
  '选择「单元测试用例」已生成的测试目录，查看目录结构与用例文件清单',
  '一键执行 run.sh：编译 gtest、运行用例，实时回显构建与执行日志',
  '汇总用例通过 / 失败 / 跳过数量，展示失败用例的断言信息与源码位置',
  '展示 lcov 覆盖率结果（行 / 分支 / 函数），并展示 doc/UNCOVERED_REPORT.md 未覆盖报告',
  '保存单元测试执行记录，支持历史查看与多次执行对比',
]

export default function UnitTestRunPage() {
  const navigate = useNavigate()

  return (
    <Card>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: 16,
        }}
      >
        <Space>
          <PlayCircleOutlined style={{ color: '#2f54eb', fontSize: 20 }} />
          <Title level={4} style={{ margin: 0 }}>
            单元测试执行
          </Title>
          <Tag color="blue">规划中</Tag>
        </Space>
        <Button
          icon={<ExperimentOutlined />}
          onClick={() => navigate('/casegen/unit')}
        >
          前往单元测试用例
        </Button>
      </div>

      <div
        style={{
          padding: '24px 28px',
          background: '#fafafa',
          border: '1px dashed #d9d9d9',
          borderRadius: 8,
        }}
      >
        <Space direction="vertical" size="middle" style={{ display: 'flex' }}>
          <div>
            <Text strong>该运行界面正在规划中</Text>
            <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
              请先在「单元测试用例」中完成源码扫描、Module 划分并生成测试目录，
              待本页面实现后即可在此编译、执行 gtest 用例并查看覆盖率与未覆盖报告。
            </Paragraph>
          </div>

          <Divider style={{ margin: '4px 0' }} />

          <div>
            <Text strong>规划中的能力</Text>
            <ul style={{ margin: '8px 0 0', paddingLeft: 20 }}>
              {PLANNED_FEATURES.map(item => (
                <li key={item} style={{ marginBottom: 6, color: '#5e6c84' }}>
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </Space>
      </div>
    </Card>
  )
}
