/**
 * 执行上下文栏（UI 修复方案 P1 1-1）。
 *
 * 执行工作台的三个执行页面（SWE.6 / SWE.4 / SWE.5）共用：
 *  - 项目下拉选择（来自 /api/projects/summary）；
 *  - SWE.6：用例版本下拉；
 *  - SWE.4/5：显示项目绑定的测试目录，并可跳转项目阶段页绑定；
 *  - 平台 / 板端 / SSH 状态标签；
 *  - 快捷按钮：板端日志抽屉、文件清理抽屉、文件推送。
 * 未选择项目时显示「临时会话」提示。
 */
import { useState } from 'react'
import { Button, Card, Drawer, Select, Space, Tag, Tooltip, Typography } from 'antd'
import {
  ApiOutlined, CloudUploadOutlined, CodeOutlined, DeleteOutlined, FolderOpenOutlined,
} from '@ant-design/icons'
import BoardLogPage from '../pages/BoardLogPage'
import CleanupDrawer from './CleanupDrawer'
import { useStore } from '../stores/useStore'
import type { ProjectSummary } from '../api/projectApi'

const { Text } = Typography

export type WorkbenchMode = 'execute' | 'unit' | 'integration'

export interface ExecutionContextBarProps {
  mode: WorkbenchMode
  projects: ProjectSummary[]
  projectId: string
  projectName?: string
  onProjectChange: (projectId: string) => void
  versions?: string[]
  activeVersion?: string
  version?: string
  onVersionChange?: (version: string) => void
  boundRoot?: string
  onNavigate: (path: string) => void
  loading?: boolean
}

export default function ExecutionContextBar({
  mode,
  projects,
  projectId,
  projectName,
  onProjectChange,
  versions = [],
  activeVersion = '',
  version = '',
  onVersionChange,
  boundRoot = '',
  onNavigate,
  loading = false,
}: ExecutionContextBarProps) {
  const [boardLogOpen, setBoardLogOpen] = useState(false)
  const [cleanupOpen, setCleanupOpen] = useState(false)
  const sshStatus = useStore((s) => s.sshStatus)
  const selected = projects.find((p) => p.project_id === projectId)

  const sshDot = sshStatus?.connected ? 'success' : sshStatus?.tested ? 'error' : 'default'
  const platform = selected?.platform || ''

  const bindStage = mode === 'unit' ? 'swe4' : 'swe5'

  return (
    <>
      <Card size="small" style={{ marginBottom: 12 }}>
        <Space wrap size={8} align="center">
          <Text type="secondary">项目</Text>
          <Select
            showSearch
            allowClear
            size="small"
            style={{ width: 260 }}
            placeholder="选择项目（不选则临时会话）"
            loading={loading}
            value={projectId || undefined}
            optionFilterProp="label"
            options={projects.map((p) => ({
              value: p.project_id,
              label: p.project_code ? `${p.name} (${p.project_code})` : p.name,
            }))}
            onChange={(value) => onProjectChange(value || '')}
          />

          {mode === 'execute' && (
            <>
              <Text type="secondary">用例版本</Text>
              <Select
                size="small"
                style={{ width: 140 }}
                placeholder={versions.length === 0 ? '无用例版本' : '选择版本'}
                disabled={!projectId || versions.length === 0}
                value={version || undefined}
                options={versions.map((v) => ({
                  value: v,
                  label: v === activeVersion ? `${v}（生效）` : v,
                }))}
                onChange={(v) => onVersionChange?.(v)}
              />
            </>
          )}

          {(mode === 'unit' || mode === 'integration') && projectId && (
            <>
              {boundRoot ? (
                <Tooltip title={`项目已绑定测试目录：${boundRoot}`}>
                  <Tag color="blue" style={{ maxWidth: 320, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    绑定目录：{boundRoot}
                  </Tag>
                </Tooltip>
              ) : (
                <Tag color="warning">项目未绑定测试目录</Tag>
              )}
              <Button
                size="small"
                icon={<FolderOpenOutlined />}
                onClick={() => onNavigate(`/projects/${projectId}/${bindStage}`)}
              >
                {boundRoot ? '修改绑定' : '去绑定'}
              </Button>
            </>
          )}

          {projectId && !selected && projectName ? (
            <Tag color="blue">项目：{projectName}</Tag>
          ) : null}
          {platform ? <Tag color="geekblue">平台：{platform}</Tag> : null}

          <Tag icon={<ApiOutlined />} color={sshDot === 'success' ? 'success' : sshDot === 'error' ? 'error' : 'default'}>
            {sshStatus?.connected ? 'SSH 已连接' : 'SSH 未连接'}
          </Tag>

          {!projectId && (
            <Tooltip title="执行结果不会归属项目">
              <Tag color="default">临时会话</Tag>
            </Tooltip>
          )}
          {!projectId && (
            <Text type="secondary" style={{ fontSize: 12 }}>执行结果不会归属项目</Text>
          )}

          <Button size="small" icon={<CodeOutlined />} onClick={() => setBoardLogOpen(true)}>
            板端日志
          </Button>
          <Button size="small" icon={<DeleteOutlined />} onClick={() => setCleanupOpen(true)}>
            文件清理
          </Button>
          <Button size="small" icon={<CloudUploadOutlined />} onClick={() => onNavigate('/tools/push')}>
            文件推送
          </Button>
        </Space>
      </Card>

      <Drawer
        title="板端实时日志"
        width="80%"
        open={boardLogOpen}
        onClose={() => setBoardLogOpen(false)}
        styles={{ body: { padding: 12 } }}
      >
        <BoardLogPage embedded />
      </Drawer>

      <CleanupDrawer
        open={cleanupOpen}
        onClose={() => setCleanupOpen(false)}
        onOpenSettings={() => {
          setCleanupOpen(false)
          onNavigate('/config/cleanup')
        }}
      />
    </>
  )
}
