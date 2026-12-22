/**
 * 执行页「配置方案」选择器。
 *
 * 列出工作区配置页维护的配置方案；切换时把该方案同步给后端当前会话，
 * 并记住项目上次使用的方案（下次打开该项目自动选中）。
 */
import { useCallback, useEffect, useState } from 'react'
import { Button, Select, Tooltip, Typography, message } from 'antd'
import { SettingOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { useStore } from '../stores/useStore'
import { setWorkspace as apiSetWorkspace, setSSHConfig as apiSetSSHConfig, setCleanupConfig as apiSetCleanupConfig, activateAIProfile } from '../api/axios'
import { loadSSHProfiles } from '../utils/sshConfigStorage'
import {
  WORKSPACE_PROFILES_EVENT,
  getProjectProfileId,
  loadProfilesStore,
  notifyProfilesChanged,
  saveProfilesStore,
  setProjectProfileId,
  type WorkspaceProfilesStore,
} from '../utils/workspaceStorage'

const { Text } = Typography

export default function WorkspaceProfileSelect({
  projectId,
  projectName,
  projectPlatform,
}: {
  projectId?: string
  projectName?: string
  projectPlatform?: string
}) {
  const navigate = useNavigate()
  const [store, setStore] = useState<WorkspaceProfilesStore | null>(null)
  const [switching, setSwitching] = useState(false)

  const reload = useCallback(() => {
    setStore(loadProfilesStore())
  }, [])

  useEffect(() => {
    reload()
    const onChange = () => reload()
    window.addEventListener(WORKSPACE_PROFILES_EVENT, onChange)
    window.addEventListener('storage', onChange)
    return () => {
      window.removeEventListener(WORKSPACE_PROFILES_EVENT, onChange)
      window.removeEventListener('storage', onChange)
    }
  }, [reload])

  const applyProfile = useCallback(async (profileId: string, remember: boolean, silent = false) => {
    const current = loadProfilesStore()
    if (!current) return
    const profile = current.profiles.find((p) => p.id === profileId)
    if (!profile) return
    setSwitching(true)
    try {
      await apiSetWorkspace(profile.config)
      saveProfilesStore({ ...current, active_profile_id: profileId })
      useStore.getState().setWorkspace(profile.config)
      // 同步切换方案关联的 SSH 配置
      if (profile.config.ssh_profile_id) {
        const ssh = loadSSHProfiles().profiles.find((p) => p.id === profile.config.ssh_profile_id)
        if (ssh) {
          try {
            await apiSetSSHConfig(ssh.config)
            useStore.getState().setSSHConfig(ssh.config)
          } catch { /* SSH 同步失败不阻塞方案切换 */ }
        }
      }
      // 同步方案默认的文件清理策略
      if (profile.config.cleanup_retention_days !== undefined) {
        try {
          await apiSetCleanupConfig({
            enabled: profile.config.cleanup_enabled ?? true,
            retention_days: profile.config.cleanup_retention_days,
            check_interval_hours: profile.config.cleanup_interval_hours ?? 6,
          })
        } catch { /* 清理策略同步失败不阻塞方案切换 */ }
      }
      if (profile.config.ai_profile_id) {
        try {
          await activateAIProfile(profile.config.ai_profile_id)
        } catch { /* AI 方案激活失败不阻塞方案切换 */ }
      }
      if (remember && projectId) setProjectProfileId(projectId, profileId)
      notifyProfilesChanged()
      if (!silent) message.success(`已加载配置方案「${profile.name}」`)
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(typeof detail === 'string' && detail ? detail : '切换配置方案失败')
    } finally {
      setSwitching(false)
    }
  }, [projectId])

  // 切换项目时自动加载：优先项目上次使用的方案，其次按关键字匹配项目名/平台，最后保持当前
  useEffect(() => {
    if (!projectId) return
    const current = loadProfilesStore()
    if (!current) return
    const remembered = getProjectProfileId(projectId)
    let targetId = remembered && current.profiles.some((p) => p.id === remembered) ? remembered : null
    if (!targetId) {
      const haystack = `${projectName || ''} ${projectPlatform || ''}`.toLowerCase()
      if (haystack.trim()) {
        const matched = current.profiles.find((p) => {
          const kws = (p.keywords || '').split(/[,，;；\s]+/).map((k) => k.trim().toLowerCase()).filter(Boolean)
          return kws.some((k) => haystack.includes(k))
        })
        if (matched) targetId = matched.id
      }
    }
    if (targetId && targetId !== current.active_profile_id) {
      void applyProfile(targetId, true, true)
    } else if (targetId && !remembered) {
      setProjectProfileId(projectId, targetId)
    }
  }, [projectId, projectName, projectPlatform, applyProfile])

  if (!store || store.profiles.length === 0) {
    return null
  }

  const active = store.profiles.find((p) => p.id === store.active_profile_id) || store.profiles[0]

  return (
    <>
      <Tooltip title={projectId
        ? '当前加载的工作区配置方案；切换后会同步给后端用于执行。已识别项目：' + (projectName || projectId) + (projectPlatform ? '（平台：' + projectPlatform + '）' : '')
        : '当前加载的工作区配置方案；切换后会同步给后端用于执行'}>
        <Text type="secondary">配置</Text>
      </Tooltip>
      <Select
        size="small"
        style={{ width: 170 }}
        value={active?.id}
        loading={switching}
        disabled={switching}
        optionFilterProp="label"
        showSearch
        options={store.profiles.map((p) => ({
          value: p.id,
          label: p.id === store.default_profile_id ? `${p.name}（默认）` : p.name,
        }))}
        onChange={(id) => void applyProfile(id, true)}
      />
      <Tooltip title="管理配置方案">
        <Button size="small" icon={<SettingOutlined />} onClick={() => navigate('/config/workspace')} />
      </Tooltip>
    </>
  )
}
