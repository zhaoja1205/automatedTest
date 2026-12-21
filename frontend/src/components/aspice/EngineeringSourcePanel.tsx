/**
 * SWE.2 / SWE.3 共享的工程代码来源面板。
 *
 * - 顶部状态条 + meta 摘要（磁盘为事实源）
 * - 下游状态：路径配置 / 已扫描 / 关注函数，可点击跳转到对应 Collapse
 * - 已上传时上传向导折叠在「重新上传 / 更换工程」里
 * - needs_repair 时显示修复入口
 */
import { useState } from 'react'
import {
  Alert, Button, Card, Collapse, Descriptions, Empty, message, Popconfirm,
  Space, Tag, Typography, Upload,
} from 'antd'
import {
  CloudUploadOutlined, DeleteOutlined, FileZipOutlined, InboxOutlined, PlusOutlined,
} from '@ant-design/icons'
import type { UploadProps } from 'antd'
import { useAspiceStore } from '../../stores/useAspiceStore'
import {
  uploadEngineering, clearEngineering, repairEngineering,
} from '../../api/aspiceApi'
import {
  notifyEngineeringChanged, refreshEngineeringState,
} from '../../utils/useEngineeringSync'
import { toKeyArray, useCollapseKeys } from '../../utils/aspiceUiState'
import EngineeringScanner from './swe3/EngineeringScanner'

const { Dragger } = Upload

export type EngineeringJumpKey = 'paths' | 'focus' | 'func_status'

interface Props {
  projectId: string
  onJump?: (key: EngineeringJumpKey) => void
}

export default function EngineeringSourcePanel({ projectId, onJump }: Props) {
  const push_d = useAspiceStore((s) => s.aspice?.swe3?.push_d)
  const engineeringState = useAspiceStore((s) => s.engineeringState)
  const setSwe3Engineering = useAspiceStore((s) => s.setSwe3Engineering)
  const applyEngineeringState = useAspiceStore((s) => s.applyEngineeringState)

  const [uploadingZip, setUploadingZip] = useState(false)
  const [clearing, setClearing] = useState(false)
  const [repairing, setRepairing] = useState(false)
  const [sampleKeys, setSampleKeys] = useCollapseKeys(`eng:${projectId}:sample`)
  const [reuploadKeys, setReuploadKeys] = useCollapseKeys(`eng:${projectId}:reupload`)
  const [zipKeys, setZipKeys] = useCollapseKeys(`eng:${projectId}:zip`)

  const engineering = engineeringState
    ? (engineeringState.meta ?? undefined)
    : push_d?.engineering
  const uploading = engineeringState?.upload_state === 'uploading'
  const busy = uploadingZip || clearing

  const fallbackDownstream = {
    module_code_sources: (push_d?.module_code_sources || [])
      .filter((m) => (m.path_patterns || []).length > 0).length,
    scan_indices: (push_d?.scan_indices || []).length,
    focus_functions: (push_d?.focus_functions || []).reduce(
      (n, f) => n + new Set([
        ...(f.focused_keys || []),
        ...(f.manual_additions || []).map((m) => m.key),
      ]).size,
      0,
    ),
  }
  const downstream = engineeringState?.downstream ?? fallbackDownstream

  const openReupload = () => {
    setReuploadKeys((prev) => (prev.includes('reupload') ? prev : [...prev, 'reupload']))
  }

  const refresh = async () => {
    try {
      await refreshEngineeringState(projectId)
    } catch { /* 状态刷新失败不阻断操作 */ }
  }

  const doUpload = async (file: File, append: boolean) => {
    setUploadingZip(true)
    try {
      const res = await uploadEngineering(projectId, file, append)
      setSwe3Engineering(res.data)
      openReupload()
      notifyEngineeringChanged(projectId)
      await refresh()
      message.success(
        `${append ? '追加' : '上传'}完成：已解析 ${res.data.total_files} 个文件`
        + `（SDK ${res.data.sdk_files} / 项目 ${res.data.custom_files}）`,
      )
    } catch (e: any) {
      message.error(e?.response?.data?.detail || e?.message || '上传失败')
    } finally {
      setUploadingZip(false)
    }
  }

  const handleClear = async () => {
    setClearing(true)
    try {
      await clearEngineering(projectId)
      setSwe3Engineering(undefined)
      notifyEngineeringChanged(projectId)
      await refresh()
      message.info('已清空工程')
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '清空失败')
    } finally {
      setClearing(false)
    }
  }

  const handleRepair = async () => {
    setRepairing(true)
    try {
      const res = await repairEngineering(projectId)
      applyEngineeringState(res.data)
      notifyEngineeringChanged(projectId)
      message.success('已修复工程代码状态')
    } catch (e: any) {
      message.error(e?.response?.data?.detail || '修复失败')
    } finally {
      setRepairing(false)
    }
  }

  const makeUploadProps = (append: boolean): UploadProps => ({
    accept: '.zip',
    multiple: false,
    showUploadList: false,
    disabled: busy,
    beforeUpload: async (file) => {
      await doUpload(file as File, append)
      return false
    },
  })

  const zipDragger = (
    <Dragger {...makeUploadProps(false)} disabled={busy} style={{ padding: 16 }}>
      <p className="ant-upload-drag-icon">
        <InboxOutlined style={{ fontSize: 36 }} />
      </p>
      <p className="ant-upload-text">点击或拖拽工程源码 .zip 到此处（覆盖上传）</p>
      <p className="ant-upload-hint">
        要求包含 <Tag>include/</Tag> 头文件根目录 + 工程代码目录（如 <Tag>src/</Tag>）
      </p>
    </Dragger>
  )

  const downstreamItem = (key: EngineeringJumpKey, label: string, count: number) => (
    onJump ? (
      <Button
        type="link"
        size="small"
        style={{ paddingInline: 4 }}
        onClick={() => onJump(key)}
      >
        {label} {count}
      </Button>
    ) : (
      <Typography.Text type="secondary">{label} {count}</Typography.Text>
    )
  )

  const downstreamBar = (
    <Space wrap size={4}>
      <Typography.Text type="secondary">下游状态：</Typography.Text>
      {downstreamItem('paths', '路径配置', downstream.module_code_sources)}
      <Typography.Text type="secondary">·</Typography.Text>
      {downstreamItem('paths', '已扫描', downstream.scan_indices)}
      <Typography.Text type="secondary">·</Typography.Text>
      {downstreamItem('focus', '关注函数', downstream.focus_functions)}
    </Space>
  )

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      {engineeringState?.needs_repair && (
        <Alert
          type="warning"
          showIcon
          message="检测到工程代码状态不一致"
          description="project.json 中的工程/扫描引用与磁盘上的 engineering_src / scan_cache 不一致，点击修复重新对齐。"
          action={
            <Button size="small" loading={repairing} onClick={() => void handleRepair()}>
              修复
            </Button>
          }
        />
      )}

      {uploading && (
        <Alert
          type="info"
          showIcon
          message="工程代码上传中…"
          description={engineering
            ? '新工程正在暂存目录接收，完成前仍使用现有工程；完成或取消后自动刷新。'
            : '新工程正在暂存目录接收，完成前不会影响已有配置。'}
        />
      )}

      <Space wrap>
        <Tag icon={<CloudUploadOutlined />} color={engineering ? 'green' : uploading ? 'orange' : 'default'}>
          {uploading ? '上传中…' : engineering ? '已上传' : '未上传'}
        </Tag>
        {engineering ? (
          <Typography.Text>
            已上传 · {engineering.total_files} 文件 · include: {engineering.include_root || '—'}
            {' '}· 代码根: {(engineering.code_roots || []).join(' / ') || '—'}
            {' '}· {engineering.uploaded_at}
          </Typography.Text>
        ) : (
          <Typography.Text type="secondary">尚未上传工程代码（SWE.2 与 SWE.3 共用同一棵 engineering_src/）</Typography.Text>
        )}
      </Space>

      {engineering ? (
        <Card
          size="small"
          title={<Space><FileZipOutlined /><span>{engineering.zip_name}</span></Space>}
          extra={
            <Space>
              <Upload {...makeUploadProps(true)}>
                <Button size="small" icon={<PlusOutlined />} loading={uploadingZip} disabled={busy}>
                  追加 zip
                </Button>
              </Upload>
              <Popconfirm title="清空工程？所有扫描结果与关注函数一并清除" onConfirm={() => void handleClear()}>
                <Button size="small" danger icon={<DeleteOutlined />} loading={clearing} disabled={busy}>
                  清空工程
                </Button>
              </Popconfirm>
            </Space>
          }
        >
          <Descriptions size="small" column={3} bordered>
            <Descriptions.Item label="上传时间">{engineering.uploaded_at}</Descriptions.Item>
            <Descriptions.Item label="include 根">{engineering.include_root || '—'}</Descriptions.Item>
            <Descriptions.Item label="代码根">
              {(engineering.code_roots || []).join(' / ') || '—'}
            </Descriptions.Item>
            <Descriptions.Item label="总文件">
              <Tag color="blue">{engineering.total_files}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="SDK 文件">
              <Tag>{engineering.sdk_files}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="项目新增">
              <Tag color="green">{engineering.custom_files}</Tag>
            </Descriptions.Item>
          </Descriptions>

          <Collapse
            size="small"
            style={{ marginTop: 8 }}
            activeKey={sampleKeys}
            onChange={(keys) => setSampleKeys(toKeyArray(keys))}
            items={[{
              key: 'sample',
              label: `文件抽样预览（${(engineering.file_tree_sample || []).length}）`,
              children: (engineering.file_tree_sample || []).length === 0 ? <Empty /> : (
                <div style={{
                  maxHeight: 140, overflow: 'auto', background: '#fafafa',
                  padding: 8, fontFamily: 'monospace', fontSize: 12,
                }}>
                  {engineering.file_tree_sample.map((f) => <div key={f}>📄 {f}</div>)}
                </div>
              ),
            }]}
          />

          <Collapse
            size="small"
            style={{ marginTop: 8 }}
            activeKey={reuploadKeys}
            onChange={(keys) => setReuploadKeys(toKeyArray(keys))}
            items={[{
              key: 'reupload',
              label: '重新上传 / 更换工程（目录直传 / zip）',
              children: (
                <Space direction="vertical" size={12} style={{ width: '100%' }}>
                  <Alert type="info" showIcon
                    message="上传向导（目录直传）"
                    description="重新选择工程目录会以原子替换方式更新 engineering_src/；新工程完成前旧工程仍可用。下方 zip 为旧浏览器 / 无 .git 时的退路。" />
                  <EngineeringScanner
                    projectId={projectId}
                    onDone={() => { openReupload(); void refresh() }}
                  />
                  {zipDragger}
                </Space>
              ),
            }]}
          />
        </Card>
      ) : (
        <Card size="small" title="上传工程代码">
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <Alert type="info" showIcon
              message="与 SWE.3 共享同一棵工程树"
              description="优先使用浏览器直接选目录（含 .git 用来做基线 diff）；无 .git 或旧浏览器时走退路 zip 上传。此目录同时供 SWE.2 §3.3.3 config database 扫描 / §4 组件设计 与 SWE.3 源码扫描使用。" />
            <EngineeringScanner
              projectId={projectId}
              onDone={() => { openReupload(); void refresh() }}
            />
            <Collapse
              size="small"
              activeKey={zipKeys}
              onChange={(keys) => setZipKeys(toKeyArray(keys))}
              items={[{
                key: 'zip-fallback',
                label: '🗜 退路方式：直接上传 .zip（旧浏览器 / 无 .git 时）',
                children: zipDragger,
              }]}
            />
          </Space>
        </Card>
      )}

      {downstreamBar}
    </Space>
  )
}
