/**
 * 工作区配置页：配置方案列表 + 表单（类似 SSH 连接配置页）。
 *
 * 左侧管理多份命名配置方案（新建/复制/重命名/删除/设为默认/导入/导出），
 * 右侧编辑选中方案的执行与报告设置。软件测试执行页可选择当前生效的方案。
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import {
  Card, Form, Input, Row, Col, Checkbox, Collapse, Button, message,
  InputNumber, Radio, Divider, Typography, List, Tag, Space, Modal, Popconfirm, Empty, Select,
  Spin, Alert,
} from 'antd'
import {
  SaveOutlined, SettingOutlined, PlusOutlined, CopyOutlined, EditOutlined,
  DeleteOutlined, CheckCircleOutlined, ImportOutlined, DownloadOutlined, EyeOutlined,
} from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { useStore } from '../stores/useStore'
import { getWorkspace, setWorkspace as apiSetWorkspace, setSSHConfig as apiSetSSHConfig, setCleanupConfig as apiSetCleanupConfig, listAIProfiles, activateAIProfile, checkLogArchivePath, previewStepCommands } from '../api/axios'
import { loadSSHProfiles, type SSHConfigProfile } from '../utils/sshConfigStorage'
import type { AIProfileSummary, CommandPreviewCase } from '../types'
import { CaseCommands } from '../components/CommandPreviewModal'
import {
  createProfileId,
  loadProfilesStore,
  mergeWorkspaceConfig,
  notifyProfilesChanged,
  saveProfilesStore,
  type WorkspaceProfile,
  type WorkspaceProfilesStore,
} from '../utils/workspaceStorage'
import type { WorkspaceConfig } from '../types'

const { Text } = Typography

function downloadJson(name: string, data: unknown) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}

export default function WorkspaceConfigPage() {
  const setWorkspace = useStore(s => s.setWorkspace)
  const [form] = Form.useForm<WorkspaceConfig>()
  const [store, setStore] = useState<WorkspaceProfilesStore | null>(null)
  const [selectedId, setSelectedId] = useState<string>('')
  const [saving, setSaving] = useState(false)
  // 日志归档目录检查中
  const [checkingArchive, setCheckingArchive] = useState(false)
  // 复位步骤命令预览
  const [resetPreviewOpen, setResetPreviewOpen] = useState(false)
  const [resetPreviewLoading, setResetPreviewLoading] = useState(false)
  const [resetPreview, setResetPreview] = useState<CommandPreviewCase | null>(null)
  const [resetPreviewError, setResetPreviewError] = useState('')
  const [serverDefaults, setServerDefaults] = useState<WorkspaceConfig | null>(null)
  const [nameModal, setNameModal] = useState<{ mode: 'new' | 'rename'; value: string } | null>(null)
  const [keywords, setKeywords] = useState('')
  const [sshProfiles, setSshProfiles] = useState<SSHConfigProfile[]>([])
  const [aiProfiles, setAiProfiles] = useState<AIProfileSummary[]>([])
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const navigate = useNavigate()
  const currentProjectId = useStore(s => s.projectId)
  const currentProjectName = useStore(s => s.projectName)
  const currentCaseVersion = useStore(s => s.caseVersion)

  const selectedProfile = store?.profiles.find((p) => p.id === selectedId) || null

  const applyStore = useCallback((next: WorkspaceProfilesStore) => {
    setStore(next)
    saveProfilesStore(next)
  }, [])

  // 读取本地 SSH 命名配置与后端 AI 配置方案，供「关联 SSH 配置」「关联 AI 配置方案」下拉使用
  useEffect(() => {
    const refresh = () => setSshProfiles(loadSSHProfiles().profiles)
    const refreshAi = () => {
      listAIProfiles()
        .then((res) => setAiProfiles(res.data.profiles || []))
        .catch(() => setAiProfiles([]))
    }
    refresh()
    refreshAi()
    window.addEventListener('focus', refresh)
    window.addEventListener('focus', refreshAi)
    window.addEventListener('storage', refresh)
    return () => {
      window.removeEventListener('focus', refresh)
      window.removeEventListener('focus', refreshAi)
      window.removeEventListener('storage', refresh)
    }
  }, [])

  /** 生效方案切换时，同步切换方案关联的 SSH 配置与文件清理策略 */
  const applySshForConfig = useCallback(async (config: WorkspaceConfig) => {
    const id = config.ssh_profile_id
    if (id) {
      const ssh = loadSSHProfiles().profiles.find((p) => p.id === id)
      if (ssh) {
        try {
          await apiSetSSHConfig(ssh.config)
          useStore.getState().setSSHConfig(ssh.config)
        } catch {
          // SSH 同步失败不阻塞配置切换
        }
      }
    }
    if (config.cleanup_retention_days !== undefined) {
      try {
        await apiSetCleanupConfig({
          enabled: config.cleanup_enabled ?? true,
          retention_days: config.cleanup_retention_days,
          check_interval_hours: config.cleanup_interval_hours ?? 6,
        })
      } catch {
        // 清理策略同步失败不阻塞配置切换
      }
    }
    if (config.ai_profile_id) {
      try {
        await activateAIProfile(config.ai_profile_id)
      } catch {
        // AI 方案激活失败不阻塞配置切换
      }
    }
  }, [])

  // 初始化：加载后端配置 + 本地配置方案（没有则用当前配置创建「默认配置」）
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      let server: WorkspaceConfig | null = null
      try {
        const res = await getWorkspace()
        server = res.data
      } catch {
        // 后端不可用时仍可使用本地方案
      }
      if (cancelled) return
      setServerDefaults(server)
      const existing = loadProfilesStore()
      if (existing) {
        // 用后端默认值补齐旧方案缺失的字段
        const profiles = existing.profiles.map((p) => ({
          ...p,
          config: server ? { ...server, ...p.config } : p.config,
        }))
        const next = { ...existing, profiles }
        applyStore(next)
        const target = profiles.find((p) => p.id === next.active_profile_id) || profiles[0]
        setSelectedId(target.id)
        setKeywords(target.keywords || '')
        form.setFieldsValue(target.config)
        setWorkspace(target.config)
        return
      }
      // 首次迁移：旧版单份 localStorage 配置或后端默认值
      let legacy: Partial<WorkspaceConfig> | null = null
      try {
        const raw = localStorage.getItem('automatedTest.workspaceConfig')
        legacy = raw ? (JSON.parse(raw) as Partial<WorkspaceConfig>) : null
      } catch { legacy = null }
      const config = server
        ? mergeWorkspaceConfig(server, legacy)
        : (legacy as WorkspaceConfig) || ({} as WorkspaceConfig)
      const id = createProfileId()
      const profile: WorkspaceProfile = {
        id,
        name: '默认配置',
        description: '从当前工作区配置迁移',
        config,
        updated_at: new Date().toISOString(),
      }
      const next: WorkspaceProfilesStore = {
        profiles: [profile],
        active_profile_id: id,
        default_profile_id: id,
      }
      applyStore(next)
      setSelectedId(id)
      setKeywords('')
      form.setFieldsValue(config)
      setWorkspace(config)
      if (server && JSON.stringify(config) !== JSON.stringify(server)) {
        try { await apiSetWorkspace(config) } catch { /* 忽略同步失败 */ }
      }
    })()
    return () => { cancelled = true }
  }, [applyStore, form, setWorkspace])

  const selectProfile = (profile: WorkspaceProfile) => {
    setSelectedId(profile.id)
    setKeywords(profile.keywords || '')
    form.setFieldsValue(profile.config)
  }

  /** 把表单当前值写回选中的方案（不改变生效状态） */
  const collectFormConfig = (): WorkspaceConfig | null => {
    if (!selectedProfile) return null
    const values = form.getFieldsValue(true)
    return { ...selectedProfile.config, ...values } as WorkspaceConfig
  }

  /** 检查日志归档目录：不存在时后端会尝试创建，成功即视为可用 */
  const handleCheckArchive = async () => {
    const path = String(form.getFieldValue('log_archive_path') || '').trim()
    if (!path) {
      message.warning('请先填写日志归档目录')
      return
    }
    setCheckingArchive(true)
    try {
      const res = await checkLogArchivePath(path)
      if (res.data.ok) {
        message.success(res.data.message || `目录可用：${res.data.path}`)
      } else {
        message.error(res.data.message || '目录不可用')
      }
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '检查失败'
      message.error(msg)
    } finally {
      setCheckingArchive(false)
    }
  }

  /** 预览复位步骤实际会下发到板端的命令（不执行、不连接 SSH） */
  const handlePreviewReset = async () => {
    const steps = String(form.getFieldValue('reset_steps') || '').trim()
    if (!steps) {
      message.warning('请先填写复位步骤')
      return
    }
    setResetPreviewOpen(true)
    setResetPreviewLoading(true)
    setResetPreviewError('')
    setResetPreview(null)
    try {
      const res = await previewStepCommands(steps)
      setResetPreview(res.data)
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '命令预览失败'
      setResetPreviewError(msg)
    } finally {
      setResetPreviewLoading(false)
    }
  }

  const handleSave = async () => {
    if (!store || !selectedProfile) return
    setSaving(true)
    try {
      await form.validateFields()
      const config = collectFormConfig()
      if (!config) return
      const isActive = store.active_profile_id === selectedProfile.id
      const next: WorkspaceProfilesStore = {
        ...store,
        profiles: store.profiles.map((p) =>
          p.id === selectedProfile.id ? { ...p, keywords, config, updated_at: new Date().toISOString() } : p,
        ),
      }
      applyStore(next)
      if (isActive) {
        await apiSetWorkspace(config)
        await applySshForConfig(config)
        setWorkspace(config)
        notifyProfilesChanged()
      }
      message.success(isActive ? '配置方案已保存并生效' : '配置方案已保存（未设为生效方案）')
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '保存失败'
      message.error(msg)
    } finally {
      setSaving(false)
    }
  }

  const handleSetActive = async () => {
    if (!store || !selectedProfile) return
    try {
      await form.validateFields()
      const config = collectFormConfig() || selectedProfile.config
      const next: WorkspaceProfilesStore = {
        ...store,
        active_profile_id: selectedProfile.id,
        profiles: store.profiles.map((p) =>
          p.id === selectedProfile.id ? { ...p, keywords, config, updated_at: new Date().toISOString() } : p,
        ),
      }
      await apiSetWorkspace(config)
      await applySshForConfig(config)
      applyStore(next)
      setWorkspace(config)
      notifyProfilesChanged()
      message.success(`「${selectedProfile.name}」已设为当前生效方案`)
    } catch (err) {
      const msg = isAxiosError(err) ? err.response?.data?.detail || err.message : '切换失败'
      message.error(msg)
    }
  }

  const handleSetDefault = () => {
    if (!store || !selectedProfile) return
    applyStore({ ...store, default_profile_id: selectedProfile.id })
    message.success(`「${selectedProfile.name}」已设为默认方案`)
  }

  const handleNameOk = () => {
    if (!store || !nameModal) return
    const name = nameModal.value.trim()
    if (!name) {
      message.warning('请输入方案名称')
      return
    }
    if (store.profiles.some((p) => p.name === name && p.id !== (nameModal.mode === 'rename' ? selectedId : ''))) {
      message.warning('已存在同名方案')
      return
    }
    if (nameModal.mode === 'rename' && selectedProfile) {
      applyStore({
        ...store,
        profiles: store.profiles.map((p) => (p.id === selectedId ? { ...p, name } : p)),
      })
      message.success('已重命名')
    } else {
      const config = (collectFormConfig() || serverDefaults || selectedProfile?.config || {}) as WorkspaceConfig
      const id = createProfileId()
      const profile: WorkspaceProfile = {
        id,
        name,
        keywords: '',
        config: { ...config },
        updated_at: new Date().toISOString(),
      }
      applyStore({ ...store, profiles: [...store.profiles, profile] })
      setSelectedId(id)
      setKeywords('')
      form.setFieldsValue(profile.config)
      message.success(`已新建方案「${name}」（复制当前表单内容）`)
    }
    setNameModal(null)
  }

  const handleCopy = () => {
    if (!store || !selectedProfile) return
    const base = selectedProfile.name.replace(/ 副本(\d*)$/, '')
    let name = `${base} 副本`
    let i = 2
    while (store.profiles.some((p) => p.name === name)) {
      name = `${base} 副本${i++}`
    }
    const config = collectFormConfig() || selectedProfile.config
    const id = createProfileId()
    const profile: WorkspaceProfile = {
      id,
      name,
      description: selectedProfile.description,
      keywords,
      config: { ...config },
      updated_at: new Date().toISOString(),
    }
    applyStore({ ...store, profiles: [...store.profiles, profile] })
    setSelectedId(id)
    form.setFieldsValue(profile.config)
    message.success(`已复制为「${name}」`)
  }

  const handleDelete = async () => {
    if (!store || !selectedProfile) return
    if (store.profiles.length <= 1) {
      message.warning('至少保留一个配置方案')
      return
    }
    const remaining = store.profiles.filter((p) => p.id !== selectedProfile.id)
    const wasActive = store.active_profile_id === selectedProfile.id
    const nextDefault = store.default_profile_id === selectedProfile.id
      ? remaining[0].id
      : store.default_profile_id
    let nextActive = wasActive ? (remaining.find((p) => p.id === nextDefault) || remaining[0]).id : store.active_profile_id
    const next: WorkspaceProfilesStore = {
      profiles: remaining,
      active_profile_id: nextActive,
      default_profile_id: nextDefault,
    }
    applyStore(next)
    if (wasActive) {
      const active = next.profiles.find((p) => p.id === nextActive) || next.profiles[0]
      try {
        await apiSetWorkspace(active.config)
        await applySshForConfig(active.config)
        setWorkspace(active.config)
        notifyProfilesChanged()
      } catch { /* 忽略 */ }
    }
    const target = next.profiles.find((p) => p.id === nextActive) || next.profiles[0]
    setSelectedId(target.id)
    setKeywords(target.keywords || '')
    form.setFieldsValue(target.config)
    message.success('已删除')
  }

  const handleExport = () => {
    if (!selectedProfile) return
    const config = collectFormConfig() || selectedProfile.config
    downloadJson(`workspace_${selectedProfile.name}.json`, { name: selectedProfile.name, keywords, config })
  }

  const handleImportFile = async (file: File) => {
    if (!store) return
    try {
      const text = await file.text()
      const parsed = JSON.parse(text)
      const rawConfig = parsed?.config && typeof parsed.config === 'object' ? parsed.config : parsed
      if (!rawConfig || typeof rawConfig !== 'object' || Array.isArray(rawConfig)) throw new Error('格式不正确')
      const baseName = (typeof parsed?.name === 'string' && parsed.name) || file.name.replace(/\.json$/i, '')
      let name = baseName
      let i = 2
      while (store.profiles.some((p) => p.name === name)) name = `${baseName} (${i++})`
      const config = serverDefaults
        ? mergeWorkspaceConfig(serverDefaults, rawConfig as Partial<WorkspaceConfig>)
        : (rawConfig as WorkspaceConfig)
      const id = createProfileId()
      const profile: WorkspaceProfile = {
        id,
        name,
        keywords: typeof parsed?.keywords === 'string' ? parsed.keywords : '',
        config,
        updated_at: new Date().toISOString(),
      }
      applyStore({ ...store, profiles: [...store.profiles, profile] })
      setSelectedId(id)
      setKeywords(profile.keywords || '')
      form.setFieldsValue(config)
      message.success(`已导入方案「${name}」`)
    } catch (e) {
      message.error(`导入失败：${(e as Error).message}`)
    }
  }

  const activeId = store?.active_profile_id
  const defaultId = store?.default_profile_id

  return (
    <div style={{ maxWidth: 1180 }}>
      <Row gutter={16} align="top">
        <Col flex="300px">
          <Card
            size="small"
            title={<><SettingOutlined style={{ marginRight: 6 }} />配置方案</>}
            extra={
              <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setNameModal({ mode: 'new', value: '' })}>
                新建
              </Button>
            }
            styles={{ body: { padding: 8 } }}
          >
            {store ? (
              <List
                size="small"
                dataSource={store.profiles}
                locale={{ emptyText: <Empty description="暂无方案" /> }}
                renderItem={(p) => (
                  <List.Item
                    onClick={() => selectProfile(p)}
                    style={{
                      cursor: 'pointer',
                      padding: '8px 10px',
                      borderRadius: 6,
                      background: p.id === selectedId ? '#e6f4ff' : undefined,
                      border: p.id === selectedId ? '1px solid #91caff' : '1px solid transparent',
                    }}
                  >
                    <div style={{ width: '100%' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 4 }}>
                        <Text strong ellipsis style={{ maxWidth: 150 }}>{p.name}</Text>
                        <Space size={2}>
                          {p.id === activeId ? <Tag color="green" style={{ marginInlineEnd: 0 }}>生效中</Tag> : null}
                          {p.id === defaultId ? <Tag color="blue" style={{ marginInlineEnd: 0 }}>默认</Tag> : null}
                        </Space>
                      </div>
                      {p.description ? (
                        <Text type="secondary" style={{ fontSize: 12 }}>{p.description}</Text>
                      ) : null}
                    </div>
                  </List.Item>
                )}
              />
            ) : (
              <Text type="secondary">加载中…</Text>
            )}
            <Divider style={{ margin: '8px 0' }} />
            <Space wrap size={4}>
              <Button size="small" icon={<CopyOutlined />} disabled={!selectedProfile} onClick={handleCopy}>复制</Button>
              <Button size="small" icon={<EditOutlined />} disabled={!selectedProfile} onClick={() => selectedProfile && setNameModal({ mode: 'rename', value: selectedProfile.name })}>重命名</Button>
              <Popconfirm title={`删除方案「${selectedProfile?.name || ''}」？`} onConfirm={() => void handleDelete()} disabled={!selectedProfile}>
                <Button size="small" danger icon={<DeleteOutlined />} disabled={!selectedProfile}>删除</Button>
              </Popconfirm>
              <Button size="small" icon={<ImportOutlined />} onClick={() => fileInputRef.current?.click()}>导入</Button>
              <Button size="small" icon={<DownloadOutlined />} disabled={!selectedProfile} onClick={handleExport}>导出</Button>
            </Space>
            <input
              ref={fileInputRef}
              type="file"
              accept=".json"
              style={{ display: 'none' }}
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) void handleImportFile(f)
                e.target.value = ''
              }}
            />
          </Card>
        </Col>

        <Col flex="auto" style={{ minWidth: 0 }}>
          <Card
            styles={{ body: { wordBreak: 'break-word', overflowWrap: 'anywhere', minWidth: 0 } }}
            title={selectedProfile ? `配置方案：${selectedProfile.name}` : '工作区配置'}
            extra={
              <Space>
                {selectedProfile && selectedProfile.id !== activeId && (
                  <Button icon={<CheckCircleOutlined />} onClick={() => void handleSetActive()}>设为当前生效</Button>
                )}
                {selectedProfile && selectedProfile.id !== defaultId && (
                  <Button onClick={handleSetDefault}>设为默认</Button>
                )}
                <Button type="primary" icon={<SaveOutlined />} loading={saving} disabled={!selectedProfile} onClick={handleSave}>
                  保存方案
                </Button>
              </Space>
            }
          >
            <Text type="secondary" style={{ display: 'block', marginBottom: 12, fontSize: 12 }}>
              当前生效方案：<Text strong>{store?.profiles.find((p) => p.id === activeId)?.name || '-'}</Text>。
              软件测试执行页顶部可切换加载的配置方案；修改后点「保存方案」，生效方案会同步给后端。
            </Text>
            <div style={{ marginBottom: 12, fontSize: 12 }}>
              <Space wrap size={6}>
                <Text type="secondary">当前项目（自动识别）：</Text>
                {currentProjectId ? (
                  <Tag color="blue">
                    {currentProjectName || currentProjectId}
                    {currentCaseVersion ? ` · 用例版本 ${currentCaseVersion}` : ''}
                  </Tag>
                ) : (
                  <Text type="secondary">未选择项目（在软件测试执行页选择项目后按关键字自动匹配方案）</Text>
                )}
              </Space>
            </div>
            <Form.Item
              label="适用关键字（项目/板卡名，逗号分隔）"
              style={{ marginBottom: 12 }}
              extra="打开项目时按项目名/平台字段匹配本方案；匹配不到则使用项目上次使用的方案或默认方案"
            >
              <Input
                value={keywords}
                disabled={!selectedProfile}
                onChange={(e) => setKeywords(e.target.value)}
                placeholder="如：海康_BW100, bowneo"
              />
            </Form.Item>
            <Form form={form} layout="vertical" size="small" disabled={!selectedProfile}>
              <Form.Item
                label="关联 SSH 配置"
                style={{ marginBottom: 12 }}
                extra="切换生效方案时同步切换板端 SSH 连接；不关联则沿用当前 SSH 连接"
              >
                <Space.Compact style={{ width: '100%' }}>
                  <Form.Item name="ssh_profile_id" noStyle>
                    <Select
                      allowClear
                      placeholder="不关联（沿用当前 SSH 连接）"
                      options={sshProfiles.map((p) => ({
                        value: p.id,
                        label: `${p.name}（${p.config.username || '?'}@${p.config.host || '未填'}）`,
                      }))}
                    />
                  </Form.Item>
                  <Button onClick={() => navigate('/config/ssh')}>管理 SSH 配置</Button>
                </Space.Compact>
              </Form.Item>
              <Form.Item
                label="关联 AI 配置方案"
                style={{ marginBottom: 12 }}
                extra="切换生效方案时同步激活该 AI 配置方案；不关联则沿用当前 AI 配置"
              >
                <Space.Compact style={{ width: '100%' }}>
                  <Form.Item name="ai_profile_id" noStyle>
                    <Select
                      allowClear
                      placeholder="不关联（沿用当前 AI 配置）"
                      options={aiProfiles.map((p) => ({
                        value: p.id,
                        label: `${p.name}（${p.ai_protocol} · ${p.ai_model}）`,
                      }))}
                    />
                  </Form.Item>
                  <Button onClick={() => navigate('/config/ai')}>管理 AI 配置</Button>
                </Space.Compact>
              </Form.Item>
              <Form.Item name="default_remote_path" label="远程工作路径" style={{ marginBottom: 12 }}>
                <Input placeholder="板端测试命令的工作目录" />
              </Form.Item>

              <Collapse size="small" style={{ marginTop: 8 }} items={[
                {
                  key: 'paths',
                  label: '路径覆盖配置',
                  forceRender: true,
                  children: (
                    <>
                      <Form.Item name="nito_override_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                        <Checkbox>启用 Nito 路径覆盖</Checkbox>
                      </Form.Item>
                      <Form.Item noStyle shouldUpdate={(prev, cur) => prev.nito_override_enabled !== cur.nito_override_enabled}>
                        {({ getFieldValue }) => getFieldValue('nito_override_enabled') ? (
                          <Form.Item name="nito_override_path" style={{ marginBottom: 8 }}>
                            <Input placeholder="板端 nito 路径，如 /app/basetech/nito" />
                          </Form.Item>
                        ) : null}
                      </Form.Item>
                      <Form.Item name="image_storage_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                        <Checkbox>启用 Image 存储路径（-f 参数替换）</Checkbox>
                      </Form.Item>
                      <Form.Item noStyle shouldUpdate={(prev, cur) => prev.image_storage_enabled !== cur.image_storage_enabled}>
                        {({ getFieldValue }) => getFieldValue('image_storage_enabled') ? (
                          <Form.Item name="image_storage_path" style={{ marginBottom: 8 }}>
                            <Input placeholder="板端图像存储目录，如 /storage/zja/picture/" />
                          </Form.Item>
                        ) : null}
                      </Form.Item>
                      <Form.Item name="cam_rotate_cfg_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                        <Checkbox>启用 Camera 翻转配置</Checkbox>
                      </Form.Item>
                      <Form.Item noStyle shouldUpdate={(prev, cur) => prev.cam_rotate_cfg_enabled !== cur.cam_rotate_cfg_enabled}>
                        {({ getFieldValue }) => getFieldValue('cam_rotate_cfg_enabled') ? (
                          <Form.Item name="cam_rotate_cfg_path" style={{ marginBottom: 8 }}>
                            <Input placeholder="板端翻转配置文件路径" />
                          </Form.Item>
                        ) : null}
                      </Form.Item>
                    </>
                  ),
                },
                {
                  key: 'download',
                  label: '拍图下载配置',
                  forceRender: true,
                  children: (
                    <>
                      <Form.Item name="image_download_enabled" valuePropName="checked" style={{ marginBottom: 4 }}>
                        <Checkbox>执行后下载图片到 PC（并清理板端）</Checkbox>
                      </Form.Item>
                      <Form.Item noStyle shouldUpdate={(prev, cur) => prev.image_download_enabled !== cur.image_download_enabled}>
                        {({ getFieldValue }) => getFieldValue('image_download_enabled') ? (
                          <Form.Item name="image_download_path" style={{ marginBottom: 8 }}>
                            <Input placeholder="PC 本地保存路径" />
                          </Form.Item>
                        ) : null}
                      </Form.Item>
                    </>
                  ),
                },
                {
                  key: 'reset',
                  label: '执行复位配置',
                  forceRender: true,
                  children: (
                    <>
                      <Form.Item
                        name="reset_enabled"
                        valuePropName="checked"
                        initialValue={false}
                        style={{ marginBottom: 4 }}
                      >
                        <Checkbox>执行完每条用例后复位</Checkbox>
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                        开启后，每执行完一条用例都会按下方「复位步骤」执行一次复位，再继续执行下一条用例；
                        复位失败只记录日志，不影响本条用例的判定结果，也不中断后续用例。
                      </div>
                      <Form.Item noStyle shouldUpdate={(prev, cur) => prev.reset_enabled !== cur.reset_enabled}>
                        {({ getFieldValue }) => getFieldValue('reset_enabled') ? (
                          <>
                            <Form.Item name="reset_steps" style={{ marginBottom: 8 }}>
                              <Input.TextArea
                                autoSize={{ minRows: 6, maxRows: 18 }}
                                style={{ fontFamily: 'monospace', fontSize: 13 }}
                                placeholder={'例如：\n1、终端A：./reset.sh\n2、等待2秒\n3、输入 gc 0'}
                              />
                            </Form.Item>
                            <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                              复位步骤的写法和解析规则与用例的「测试步骤」完全相同：按序号分行，支持多终端（终端A / 终端B）、
                              等待、交互输入、路径覆盖等，执行时同样会经过 sudo 注入与路径替换。
                            </div>
                            <Button
                              size="small"
                              icon={<EyeOutlined />}
                              onClick={handlePreviewReset}
                              style={{ marginBottom: 8 }}
                            >
                              查看将执行的复位命令
                            </Button>
                          </>
                        ) : null}
                      </Form.Item>
                    </>
                  ),
                },
                {
                  key: 'log',
                  label: '日志备注配置',
                  forceRender: true,
                  children: (
                    <>
                      <Form.Item name="case_log_max_kb" initialValue={2048} label="执行日志上限 (KB)" style={{ marginBottom: 8 }}>
                        <InputNumber min={0} step={256} precision={0} style={{ width: '100%' }} />
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                        0 表示不限制；超过上限时从后往前截取，只保留日志末尾（最近输出），前部截断。
                        作用于每条用例执行结果保存的日志文件（开启下方「日志归档」时，归档文件不受该上限影响）。
                      </div>
                      <Form.Item
                        name="log_archive_enabled"
                        valuePropName="checked"
                        initialValue={false}
                        style={{ marginBottom: 4 }}
                      >
                        <Checkbox>启用日志归档（另存一份完整日志）</Checkbox>
                      </Form.Item>
                      <Form.Item
                        noStyle
                        shouldUpdate={(prev, cur) => prev.log_archive_enabled !== cur.log_archive_enabled}
                      >
                        {({ getFieldValue }) => getFieldValue('log_archive_enabled') ? (
                          <>
                            <Form.Item name="log_archive_path" style={{ marginBottom: 8 }}>
                              <Input
                                placeholder="PC 本地归档目录，如 /home/user/logs 或 ~/logs"
                                addonAfter={
                                  <Button
                                    type="link"
                                    size="small"
                                    icon={<CheckCircleOutlined />}
                                    loading={checkingArchive}
                                    onClick={handleCheckArchive}
                                    style={{ padding: 0, height: 'auto' }}
                                  >
                                    检查目录
                                  </Button>
                                }
                              />
                            </Form.Item>
                            <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                              执行测试时，把每条用例的完整日志（不受「执行日志上限」截断）另外保存到
                              {' '}<code>{'<归档目录>/<Sheet>/<用例编号>/'}</code>{' '}
                              下，多终端日志一并保存；目录不存在会自动创建，重名自动追加序号，不会覆盖历史日志。
                            </div>
                          </>
                        ) : null}
                      </Form.Item>
                      <Form.Item name="log_remark_mode" initialValue="image" label="备注列日志格式" style={{ marginBottom: 12 }}>
                        <Radio.Group optionType="button" buttonStyle="solid">
                          <Radio.Button value="image">图片</Radio.Button>
                          <Radio.Button value="text">文字</Radio.Button>
                        </Radio.Group>
                      </Form.Item>
                      <Form.Item
                        name="log_remark_max_lines"
                        initialValue={0}
                        label="备注最大日志行数"
                        style={{ marginBottom: 8 }}
                        extra={
                          '超过该行数时从后往前截取，只保留日志末尾（最近输出），前部省略并在开头标注省略行数；'
                          + '多终端日志按终端平均分配行数，保证每个终端都还在。0 表示不限制。'
                        }
                      >
                        <InputNumber min={0} max={1000000} step={50} precision={0} style={{ width: '100%' }} />
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 12 }}>
                        作用于「备注」列的日志图片与日志文本框（不含执行日志文件本身，文件上限见上方「执行日志上限」）。
                      </div>
                      <Form.Item noStyle shouldUpdate={(prev, cur) => prev.log_remark_mode !== cur.log_remark_mode}>
                        {({ getFieldValue }) => getFieldValue('log_remark_mode') === 'image' ? (
                          <>
                            <Row gutter={12}>
                              <Col span={8}>
                                <Form.Item name="log_image_render_width" initialValue={400} label="渲染分辨率宽度 (px)" style={{ marginBottom: 8 }}>
                                  <InputNumber min={200} max={1200} step={20} style={{ width: '100%' }} />
                                </Form.Item>
                              </Col>
                              <Col span={8}>
                                <Form.Item name="log_image_display_width" initialValue={320} label="Excel 显示宽度 (px)" style={{ marginBottom: 8 }}>
                                  <InputNumber min={100} max={800} step={20} style={{ width: '100%' }} />
                                </Form.Item>
                              </Col>
                              <Col span={8}>
                                <Form.Item name="log_image_max_height" initialValue={520} label="图片最大高度 (px)" style={{ marginBottom: 8 }}>
                                  <InputNumber min={120} max={1200} step={20} style={{ width: '100%' }} />
                                </Form.Item>
                              </Col>
                            </Row>
                            <Row gutter={12}>
                              <Col span={8}>
                                <Form.Item name="remark_image_padding" initialValue={12} label="备注图片留白 (px)" style={{ marginBottom: 8 }}>
                                  <InputNumber min={0} max={60} step={2} style={{ width: '100%' }} />
                                </Form.Item>
                              </Col>
                              <Col span={8}>
                                <Form.Item name="remark_image_gap" initialValue={16} label="备注多图间距 (px)" style={{ marginBottom: 8 }}>
                                  <InputNumber min={0} max={100} step={2} style={{ width: '100%' }} />
                                </Form.Item>
                              </Col>
                            </Row>
                            <Form.Item
                              name="log_image_full_text"
                              valuePropName="checked"
                              initialValue={false}
                              style={{ marginBottom: 4 }}
                            >
                              <Checkbox>渲染完整日志文本（不省略任何行）</Checkbox>
                            </Form.Item>
                            <Form.Item
                              noStyle
                              shouldUpdate={(prev, cur) =>
                                prev.log_image_full_text !== cur.log_image_full_text}
                            >
                              {({ getFieldValue }) => getFieldValue('log_image_full_text') ? (
                                <Form.Item
                                  name="log_image_full_text_scale"
                                  initialValue={100}
                                  label="完整日志在 Excel 中的缩放 (%)"
                                  style={{ marginBottom: 8 }}
                                  extra={
                                    '图片先按完整日志行数渲染（此时「图片最大高度」只用于估算字号，不再截断），'
                                    + '再缩放到该比例：100 表示填满单元格行高上限，数值调小图片更矮、文字更小，避免备注列过高。'
                                  }
                                >
                                  <InputNumber min={10} max={100} step={5} style={{ width: '100%' }} />
                                </Form.Item>
                              ) : null}
                            </Form.Item>
                            <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                              先按「渲染分辨率宽度」生成图片，再缩放到「Excel 显示宽度」；未开启完整日志时，超过最大高度的部分只保留命令、AI 证据和末尾结论。
                              备注列图片距单元格上/左/右/下各留「备注图片留白」，同一格内日志图与截图之间再留「备注多图间距」。
                            </div>
                          </>
                        ) : (
                          <>
                            <Form.Item
                              name="log_text_box_width"
                              initialValue={360}
                              label="文本框宽度 (px)"
                              style={{ marginBottom: 8 }}
                              extra={
                                '日志全文写入「备注」单元格里的文本框（不再占用单元格文本），字号按宽度与日志行数自适应；'
                                + '超出文本框范围的部分会被隐藏，拖动放大文本框即可查看后面的日志。'
                              }
                            >
                              <InputNumber min={160} max={800} step={20} style={{ width: '100%' }} />
                            </Form.Item>
                            <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                              备注列将创建一个文本框，把执行日志全文放进去，超出框体的部分隐藏，不生成图片。
                            </div>
                          </>
                        )}
                      </Form.Item>
                    </>
                  ),
                },
                {
                  key: 'report',
                  label: '报告生成配置',
                  forceRender: true,
                  children: (
                    <>
                      <Form.Item
                        name="generate_bug_list"
                        valuePropName="checked"
                        initialValue={true}
                        style={{ marginBottom: 4 }}
                      >
                        <Checkbox>下载结果时生成 BugList</Checkbox>
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                        开启后，执行结束时由 AI 为失败用例生成 Bug 描述与 Severity，
                        下载结果报告时自动登记到「BugList统计」页；
                        关闭后下载副本保留工作簿原有的 BugList 内容，也不再调用 AI 生成 Bug 描述。
                      </div>
                    </>
                  ),
                },
                {
                  key: 'cleanup',
                  label: '文件清理与推送默认配置',
                  forceRender: true,
                  children: (
                    <>
                      <Row gutter={12}>
                        <Col span={8}>
                          <Form.Item name="cleanup_enabled" valuePropName="checked" initialValue={true} style={{ marginBottom: 8 }}>
                            <Checkbox>启用上传文件自动清理</Checkbox>
                          </Form.Item>
                        </Col>
                        <Col span={8}>
                          <Form.Item name="cleanup_retention_days" initialValue={3} label="文件保留天数" style={{ marginBottom: 8 }}>
                            <InputNumber min={1} max={365} precision={0} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                        <Col span={8}>
                          <Form.Item name="cleanup_interval_hours" initialValue={6} label="检查间隔 (小时)" style={{ marginBottom: 8 }}>
                            <InputNumber min={1} max={168} precision={0} style={{ width: '100%' }} />
                          </Form.Item>
                        </Col>
                      </Row>
                      <Form.Item
                        name="push_default_remote_path"
                        label="文件推送默认目标目录"
                        style={{ marginBottom: 8 }}
                        extra="文件推送页的「目标目录」默认值（可临时修改）"
                      >
                        <Input placeholder="如 /app/basetech/lib" />
                      </Form.Item>
                    </>
                  ),
                },
                {
                  key: 'output',
                  label: '输出与单元测试配置',
                  forceRender: true,
                  children: (
                    <>
                      <Row gutter={12}>
                        <Col span={12}>
                          <Form.Item name="output_dir" initialValue="output" label="执行输出目录" style={{ marginBottom: 8 }}>
                            <Input placeholder="output" />
                          </Form.Item>
                        </Col>
                        <Col span={12}>
                          <Form.Item name="auto_save" valuePropName="checked" initialValue={true} style={{ marginBottom: 8 }}>
                            <Checkbox>执行完成后自动保存结果</Checkbox>
                          </Form.Item>
                        </Col>
                      </Row>
                      <Row gutter={12}>
                        <Col span={12}>
                          <Form.Item name="unit_test_root" label="单元测试默认测试目录" style={{ marginBottom: 8 }}>
                            <Input placeholder="单元测试代码/构建目录" />
                          </Form.Item>
                        </Col>
                        <Col span={12}>
                          <Form.Item name="unit_test_environment" label="单元测试报告默认「测试环境」" style={{ marginBottom: 8 }}>
                            <Input placeholder="host gtest + stubs" />
                          </Form.Item>
                        </Col>
                      </Row>
                    </>
                  ),
                },
                {
                  key: 'judge',
                  label: 'AI 判定配置',
                  forceRender: true,
                  children: (
                    <>
                      <Form.Item
                        name="judge_log_max_kb"
                        initialValue={0}
                        label="判定日志上限 (KB)"
                        style={{ marginBottom: 8 }}
                      >
                        <InputNumber min={0} step={1} precision={0} style={{ width: '100%' }} />
                      </Form.Item>
                      <div style={{ color: '#888', fontSize: 12, marginBottom: 8 }}>
                        0 表示不限制；超过上限时从日志末尾截取（保留最近的输出）。
                      </div>
                    </>
                  ),
                },
              ]} />
            </Form>
          </Card>
        </Col>
      </Row>

      <Modal
        title={nameModal?.mode === 'rename' ? '重命名配置方案' : '新建配置方案'}
        open={!!nameModal}
        onCancel={() => setNameModal(null)}
        onOk={handleNameOk}
        okText="确定"
        destroyOnClose
      >
        <Input
          autoFocus
          placeholder="方案名称，如「台架 A - 默认」"
          value={nameModal?.value || ''}
          onChange={(e) => setNameModal((prev) => (prev ? { ...prev, value: e.target.value } : prev))}
          onPressEnter={handleNameOk}
        />
        {nameModal?.mode === 'new' ? (
          <Text type="secondary" style={{ display: 'block', marginTop: 8, fontSize: 12 }}>
            新方案会复制当前表单内容，可在右侧修改后点「保存方案」。
          </Text>
        ) : null}
      </Modal>

      <Modal
        open={resetPreviewOpen}
        onCancel={() => setResetPreviewOpen(false)}
        footer={null}
        width={1000}
        title="复位步骤将执行的命令"
        styles={{ body: { paddingTop: 12, maxHeight: '75vh', overflow: 'auto' } }}
      >
        {resetPreviewLoading ? (
          <div style={{ textAlign: 'center', padding: '40px 0' }}>
            <Spin tip="解析命令..." />
          </div>
        ) : resetPreviewError ? (
          <Alert type="error" showIcon message={resetPreviewError} />
        ) : resetPreview ? (
          <>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 8 }}>
              以下为复位步骤实际下发到板端的命令（当前填写的步骤，无需先保存配置）；
              sudo 密码不会显示，执行时自动注入。
            </Typography.Paragraph>
            <CaseCommands data={resetPreview} />
          </>
        ) : null}
      </Modal>
    </div>
  )
}
