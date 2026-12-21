/**
 * 阶段版本操作条（swe1~swe6 共用）。
 *
 * 生效版本下拉切换（二次确认）、版本号+备注输入、保存版本（同名冲突弹窗确认覆盖）、
 * 版本列表（active 标记、引用数、删除）。保存前由父页面把当前工作副本落盘。
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Button, Card, Input, Modal, Select, Space, Tag, Tooltip, Typography, message,
} from 'antd'
import { DeleteOutlined, SaveOutlined } from '@ant-design/icons'
import {
  activateStageVersion, deleteStageVersion, listStageVersions, saveStageVersion,
  type StageVersion, type StageVersionStage,
} from '../api/stageVersionApi'

const { Text } = Typography

interface Props {
  projectId: string
  stage: StageVersionStage
  /** 父页面变化时递增以触发重新拉取（例如旧用例版本管理卡片操作后） */
  refreshKey?: number
  disabled?: boolean
  /** 保存快照前先把当前工作副本落盘（ASPICE 阶段用） */
  beforeSave?: () => Promise<void>
  /** 激活版本写回工作副本后的回调 */
  onActivated?: (versionName: string) => Promise<void> | void
  /** 新保存/覆盖版本后的回调 */
  onSaved?: () => Promise<void> | void
  /** 删除版本后的回调 */
  onDeleted?: () => Promise<void> | void
}

function errDetail(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object') {
    const msg = (detail as { message?: unknown }).message
    if (typeof msg === 'string' && msg) return msg
  }
  return fallback
}

function errStatus(e: unknown): number | undefined {
  return (e as { response?: { status?: number } })?.response?.status
}

function conflictVersion(e: unknown): StageVersion | null {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (!detail || typeof detail !== 'object') return null
  const d = detail as { code?: string; version?: StageVersion }
  return d.code === 'version_exists' && d.version ? d.version : null
}

function formatSize(bytes: number): string {
  if (!bytes) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export default function StageVersionBar({
  projectId, stage, refreshKey = 0, disabled = false, beforeSave,
  onActivated, onSaved, onDeleted,
}: Props) {
  const [versions, setVersions] = useState<StageVersion[]>([])
  const [active, setActive] = useState('')
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [switching, setSwitching] = useState(false)
  const [deleting, setDeleting] = useState('')
  const [name, setName] = useState('')
  const [note, setNote] = useState('')

  const load = useCallback(async () => {
    if (!projectId || !stage) return
    setLoading(true)
    try {
      const res = await listStageVersions(projectId, stage)
      setVersions(res.data.versions || [])
      setActive(res.data.active || '')
    } catch (e) {
      message.error(errDetail(e, '加载阶段版本失败'))
      setVersions([])
      setActive('')
    } finally {
      setLoading(false)
    }
  }, [projectId, stage])

  useEffect(() => {
    void load()
  }, [load, refreshKey])

  const activeVersion = useMemo(
    () => versions.find((v) => v.active) || versions.find((v) => v.canonical === active),
    [versions, active],
  )

  const doSave = async (versionName: string, versionNote: string, force: boolean) => {
    setSaving(true)
    try {
      if (!force && beforeSave) await beforeSave()
      const res = await saveStageVersion(projectId, stage, {
        name: versionName,
        note: versionNote,
        force,
      })
      const v = res.data.version
      message.success(
        res.data.overwritten
          ? `已覆盖版本 ${v.name}（第 ${v.revision} 版）`
          : `已保存版本 ${v.name}`,
      )
      setName('')
      setNote('')
      await load()
      await onSaved?.()
    } catch (e) {
      const existing = conflictVersion(e)
      if (existing) {
        Modal.confirm({
          title: `版本号「${existing.name}」已存在，是否覆盖？`,
          width: 480,
          okText: '覆盖保存',
          okButtonProps: { danger: true },
          cancelText: '取消',
          content: (
            <Space direction="vertical" size={4} style={{ width: '100%' }}>
              <div>创建时间：{existing.created_at || '—'}　创建人：{existing.created_by || '—'}</div>
              <div>更新时间：{existing.updated_at || '—'}　修订：第 {existing.revision} 版</div>
              <div>备注：{existing.note || '—'}</div>
              <div>大小：{formatSize(existing.size)}</div>
              {existing.active ? (
                <Text type="warning">该版本当前处于生效状态，覆盖后工作副本将保留当前内容。</Text>
              ) : null}
              {existing.referenced_runs > 0 ? (
                <Text type="warning">
                  该版本已被 {existing.referenced_runs} 条执行记录引用，覆盖后历史记录仍指向该版本号。
                </Text>
              ) : null}
              <Text type="secondary">覆盖前旧快照会备份到 .history，可回溯。</Text>
            </Space>
          ),
          onOk: async () => {
            await doSave(versionName, versionNote, true)
          },
        })
        return
      }
      message.error(errDetail(e, '保存阶段版本失败'))
    } finally {
      setSaving(false)
    }
  }

  const handleSave = async () => {
    const trimmed = name.trim()
    if (!trimmed) {
      message.warning('请输入版本号')
      return
    }
    await doSave(trimmed, note.trim(), false)
  }

  const handleActivate = (canonical: string) => {
    if (!canonical || canonical === active) return
    const target = versions.find((v) => v.canonical === canonical)
    if (!target) return
    Modal.confirm({
      title: `切换到版本「${target.name}」？`,
      content: stage === 'swe6'
        ? '切换后该版本将成为项目生效用例版本，并加载到当前会话（会替换当前会话中的用例）。'
        : '切换后当前阶段的工作副本会被该版本快照覆盖，未保存的修改将丢失。',
      okText: '切换',
      cancelText: '取消',
      onOk: async () => {
        setSwitching(true)
        try {
          const res = await activateStageVersion(projectId, stage, target.name)
          message.success(`已切换到版本 ${target.name}`)
          setVersions(res.data.versions || [])
          setActive(res.data.active || target.canonical)
          await onActivated?.(res.data.active_name || target.name)
        } catch (e) {
          message.error(errDetail(e, '切换版本失败'))
        } finally {
          setSwitching(false)
        }
      },
    })
  }

  const handleDelete = (version: StageVersion) => {
    if (version.active) return
    Modal.confirm({
      title: `删除版本「${version.name}」？`,
      content: version.referenced_runs > 0
        ? `该版本已被 ${version.referenced_runs} 条执行记录引用，删除后执行记录中的版本号将无法回溯到用例快照。`
        : '删除后快照与历史备份将一并移除，不可恢复。',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        setDeleting(version.name)
        try {
          await deleteStageVersion(projectId, stage, version.name)
          message.success(`已删除版本 ${version.name}`)
          await load()
          await onDeleted?.()
        } catch (e) {
          if (errStatus(e) === 409) {
            const detail = (e as {
              response?: { data?: { detail?: { code?: string; message?: string } } }
            })?.response?.data?.detail
            if (detail?.code === 'version_referenced') {
              Modal.confirm({
                title: '版本已被执行记录引用',
                content: detail.message || '仍要强制删除吗？',
                okText: '强制删除',
                okButtonProps: { danger: true },
                cancelText: '取消',
                onOk: async () => {
                  try {
                    await deleteStageVersion(projectId, stage, version.name, true)
                    message.success(`已强制删除版本 ${version.name}`)
                    await load()
                    await onDeleted?.()
                  } catch (err) {
                    message.error(errDetail(err, '删除版本失败'))
                  }
                },
              })
              return
            }
          }
          message.error(errDetail(e, '删除版本失败'))
        } finally {
          setDeleting('')
        }
      },
    })
  }

  return (
    <Card size="small" style={{ marginBottom: 12 }} loading={loading && versions.length === 0}>
      <Space direction="vertical" size={8} style={{ width: '100%' }}>
        <Space wrap align="center">
          <Text strong>阶段版本</Text>
          <Select
            size="small"
            style={{ width: 200 }}
            placeholder="暂无保存版本"
            value={activeVersion?.canonical || undefined}
            loading={switching}
            disabled={disabled || switching || versions.length === 0}
            options={versions.map((v) => ({
              value: v.canonical,
              label: `${v.name}${v.active ? '（生效）' : ''}${v.revision > 1 ? ` · r${v.revision}` : ''}`,
            }))}
            onChange={(v) => handleActivate(v)}
          />
          {activeVersion ? (
            <Text type="secondary" style={{ fontSize: 12 }}>
              生效版本：{activeVersion.name}
              {activeVersion.note ? ` · ${activeVersion.note}` : ''}
              {activeVersion.created_at ? ` · ${activeVersion.created_at}` : ''}
            </Text>
          ) : (
            <Text type="secondary" style={{ fontSize: 12 }}>尚未保存过版本</Text>
          )}
        </Space>

        <Space wrap align="center">
          <Input
            size="small"
            style={{ width: 180 }}
            placeholder="版本号（如 V1.0）"
            value={name}
            maxLength={64}
            disabled={disabled}
            onChange={(e) => setName(e.target.value)}
            onPressEnter={() => void handleSave()}
          />
          <Input
            size="small"
            style={{ width: 260 }}
            placeholder="版本说明（可选）"
            value={note}
            disabled={disabled}
            onChange={(e) => setNote(e.target.value)}
            onPressEnter={() => void handleSave()}
          />
          <Button
            size="small"
            type="primary"
            icon={<SaveOutlined />}
            loading={saving}
            disabled={disabled || !name.trim()}
            onClick={() => void handleSave()}
          >
            保存版本
          </Button>
        </Space>

        <Space wrap size={[6, 6]}>
          {versions.length === 0 ? (
            <Text type="secondary" style={{ fontSize: 12 }}>
              保存版本会把当前阶段工作副本存为不可变快照，可随时切换回来。
            </Text>
          ) : versions.map((v) => {
            const tip = (
              <div>
                <div>版本：{v.name}（第 {v.revision} 版）</div>
                <div>创建：{v.created_at || '—'}　更新：{v.updated_at || '—'}</div>
                <div>备注：{v.note || '—'}</div>
                <div>大小：{formatSize(v.size)}</div>
                {v.referenced_runs > 0 ? <div>被 {v.referenced_runs} 条执行记录引用</div> : null}
              </div>
            )
            return (
              <Tooltip key={v.canonical} title={tip}>
                <Tag
                  color={v.active ? 'green' : 'default'}
                  style={{ cursor: v.active || disabled ? 'default' : 'pointer' }}
                  closable={!v.active && !disabled}
                  closeIcon={deleting === v.name ? undefined : <DeleteOutlined />}
                  onClose={(e) => {
                    e.preventDefault()
                    handleDelete(v)
                  }}
                  onClick={() => {
                    if (!v.active && !disabled) handleActivate(v.canonical)
                  }}
                >
                  {v.name}
                  {v.revision > 1 ? ` · r${v.revision}` : ''}
                  {v.active ? '（生效）' : ''}
                  {v.referenced_runs > 0 ? ` · 引用${v.referenced_runs}` : ''}
                </Tag>
              </Tooltip>
            )
          })}
        </Space>
      </Space>
    </Card>
  )
}
