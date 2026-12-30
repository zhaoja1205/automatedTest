/**
 * 单元测试用例树：类别 → 器件 → 用例。
 *
 * 用例节点显示运行状态（通过 / 失败 / 未运行 / 缺脚本），点击后由页面加载报告。
 */
import { useEffect, useMemo, useState } from 'react'
import { Button, Empty, Popconfirm, Space, Tag, Tooltip, Tree, Typography } from 'antd'
import type { DataNode } from 'antd/es/tree'
import {
  ApartmentOutlined,
  ClusterOutlined,
  DeleteOutlined,
  FileOutlined,
  PlayCircleOutlined,
} from '@ant-design/icons'
import type { UnitTestTree, UnitTestCaseInfo } from '../../types/unitRun'

const { Text } = Typography

/** 把扫描结果中的全部用例摊平，便于按目录查找 / 统计。 */
export function flattenCases(tree: UnitTestTree | null): UnitTestCaseInfo[] {
  if (!tree) return []
  const cases: UnitTestCaseInfo[] = []
  tree.categories.forEach(category => {
    category.devices.forEach(device => {
      cases.push(...device.cases)
    })
  })
  return cases
}

/** 用例代码是否还是空占位（没有 test_*.cpp 或全部为空）。 */
export function hasNoTestCases(caseInfo: UnitTestCaseInfo): boolean {
  const files = caseInfo.test_files ?? []
  if (files.length === 0) return true
  return files.every(file => file.is_empty)
}

/** 用例状态标签：失败 > 空用例 > 通过 > 未运行 > 缺脚本。 */
export function caseStatusTag(caseInfo: UnitTestCaseInfo) {
  const summary = caseInfo.summary
  if (summary.failed > 0) {
    return <Tag color="red">失败 {summary.failed}</Tag>
  }
  if (hasNoTestCases(caseInfo)) {
    return <Tag color="gold">空用例</Tag>
  }
  if (summary.has_report) {
    if (summary.tests === 0) {
      return <Tag color="orange">无用例</Tag>
    }
    return <Tag color="green">通过 {summary.passed}</Tag>
  }
  if (!caseInfo.has_script) {
    return <Tag color="orange">缺 run.sh</Tag>
  }
  return <Tag>未运行</Tag>
}

interface UnitCaseTreeProps {
  tree: UnitTestTree | null
  selectedDirectory: string | null
  runningDirectory: string | null
  clearingDirectory: string | null
  onSelect: (caseInfo: UnitTestCaseInfo) => void
  onRun: (caseInfo: UnitTestCaseInfo) => void
  onClear: (caseInfo: UnitTestCaseInfo) => void
  /** 运行按钮提示文案；集成测试不包含 coverage */
  runHint?: string
}

export function UnitCaseTree({
  tree,
  selectedDirectory,
  runningDirectory,
  clearingDirectory,
  onSelect,
  onRun,
  onClear,
  runHint = '运行 run.sh（build + gtest + coverage）',
}: UnitCaseTreeProps) {
  const [expandedKeys, setExpandedKeys] = useState<React.Key[]>([])

  const { treeData, casesByKey } = useMemo(() => {
    const map = new Map<string, UnitTestCaseInfo>()
    const data: DataNode[] = []
    if (!tree) return { treeData: data, casesByKey: map }

    tree.categories.forEach(category => {
      const categoryKey = `category:${category.name}`
      const caseCount = category.devices.reduce((sum, device) => sum + device.cases.length, 0)
      const devices: DataNode[] = category.devices.map(device => {
        const deviceKey = `device:${category.name}/${device.name}`
        const caseNodes: DataNode[] = device.cases.map(caseInfo => {
          map.set(caseInfo.directory, caseInfo)
          const isRunning = runningDirectory === caseInfo.directory
          const isClearing = clearingDirectory === caseInfo.directory
          // 同一时间只允许一个用例在执行 / 清除，避免运行结果互相覆盖
          const otherBusy = (
            (runningDirectory !== null && !isRunning)
            || (clearingDirectory !== null && !isClearing)
          )
          return {
            key: caseInfo.directory,
            icon: <FileOutlined />,
            title: (
              <Space size={6} wrap>
                {caseInfo.number ? <Tag color="blue">{caseInfo.number}</Tag> : null}
                <Text>{caseInfo.label}</Text>
                {caseStatusTag(caseInfo)}
                <Space
                  size={0}
                  onClick={event => event.stopPropagation()}
                >
                  <Tooltip title={caseInfo.has_script ? runHint : '该用例缺少 run.sh'}>
                    <Button
                      type="text"
                      size="small"
                      icon={<PlayCircleOutlined />}
                      loading={isRunning}
                      disabled={!caseInfo.has_script || isClearing || otherBusy}
                      onClick={() => onRun(caseInfo)}
                    />
                  </Tooltip>
                  <Popconfirm
                    title="清除构建与报告产物？"
                    description="将删除该用例的 build/ 与 doc/，用例代码与 mirror 不受影响。"
                    okText="清除"
                    cancelText="取消"
                    okButtonProps={{ danger: true }}
                    onConfirm={() => onClear(caseInfo)}
                  >
                    <Button
                      type="text"
                      size="small"
                      danger
                      title="清除 build/ 与 doc/"
                      icon={<DeleteOutlined />}
                      loading={isClearing}
                      disabled={isRunning || otherBusy}
                    />
                  </Popconfirm>
                </Space>
              </Space>
            ),
          }
        })
        return {
          key: deviceKey,
          selectable: false,
          icon: <ClusterOutlined />,
          title: (
            <Space size={6} wrap>
              {device.number ? <Tag>{device.number}</Tag> : null}
              <Text strong>{device.label || device.name}</Text>
              <Text type="secondary" style={{ fontSize: 12 }}>
                {device.cases.length} 个用例
              </Text>
            </Space>
          ),
          children: caseNodes,
        }
      })
      data.push({
        key: categoryKey,
        selectable: false,
        icon: <ApartmentOutlined />,
        title: (
          <Space size={6} wrap>
            {category.number ? <Tag color="geekblue">{category.number}</Tag> : null}
            <Text strong>{category.label || category.name}</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>{caseCount} 个用例</Text>
          </Space>
        ),
        children: devices,
      })
    })
    return { treeData: data, casesByKey: map }
  }, [tree, runningDirectory, clearingDirectory, onRun, onClear, runHint])

  // 扫描结果变化时默认展开全部非叶子节点，方便直接看到用例
  useEffect(() => {
    if (!tree) {
      setExpandedKeys([])
      return
    }
    const keys: React.Key[] = []
    tree.categories.forEach(category => {
      keys.push(`category:${category.name}`)
      category.devices.forEach(device => {
        keys.push(`device:${category.name}/${device.name}`)
      })
    })
    setExpandedKeys(keys)
  }, [tree])

  if (!tree) return null

  return (
    <Tree
      blockNode
      showIcon
      treeData={treeData}
      expandedKeys={expandedKeys}
      onExpand={keys => setExpandedKeys(keys)}
      selectedKeys={selectedDirectory ? [selectedDirectory] : []}
      onSelect={(_keys, info) => {
        const caseInfo = casesByKey.get(String(info.node.key))
        if (caseInfo) onSelect(caseInfo)
      }}
      style={{ background: 'transparent' }}
    />
  )
}

/** 无扫描结果 / 无用例时的空状态。 */
export function UnitCaseTreeEmpty() {
  return (
    <Empty
      image={Empty.PRESENTED_IMAGE_SIMPLE}
      description={
        <>
          <div>暂无用例</div>
          <div style={{ fontSize: 12 }}>输入测试目录并点击「扫描目录」</div>
        </>
      }
    />
  )
}
