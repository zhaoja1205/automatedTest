/**
 * 工作区配置的浏览器本地持久化。
 *
 * 后端配置按 session 保存，新标签页/浏览器重启会拿到默认值，
 * 因此额外在 localStorage 中保留一份，加载时覆盖后端默认值并同步回后端。
 *
 * 同时支持「配置方案」：多份命名的工作区配置保存在 localStorage，
 * 软件测试执行页选择当前生效的方案，切换时把该方案同步给后端。
 */
import type { WorkspaceConfig } from '../types'

/** 工作区配置的 localStorage key（所有标签页共享，当前生效配置的扁平副本） */
const WORKSPACE_STORAGE_KEY = 'automatedTest.workspaceConfig'
/** 配置方案列表 */
const PROFILES_STORAGE_KEY = 'automatedTest.workspaceProfiles'
/** 项目 → 上次使用的配置方案 id */
const PROJECT_PROFILE_STORAGE_KEY = 'automatedTest.projectWorkspaceProfile'

export interface WorkspaceProfile {
  id: string
  name: string
  description?: string
  /** 适用项目/板卡关键字（逗号分隔），执行页按当前项目名/平台自动匹配方案 */
  keywords?: string
  config: WorkspaceConfig
  updated_at: string
}

export interface WorkspaceProfilesStore {
  profiles: WorkspaceProfile[]
  active_profile_id: string
  default_profile_id: string
}

function newId(): string {
  return `wp_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`
}

export function createProfileId(): string {
  return newId()
}

export function loadProfilesStore(): WorkspaceProfilesStore | null {
  try {
    if (typeof localStorage === 'undefined') return null
    const raw = localStorage.getItem(PROFILES_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<WorkspaceProfilesStore>
    if (!parsed || !Array.isArray(parsed.profiles) || parsed.profiles.length === 0) return null
    const profiles = parsed.profiles.filter(
      (p): p is WorkspaceProfile => !!p && typeof p.id === 'string' && typeof p.name === 'string' && !!p.config && typeof p.config === 'object',
    )
    if (profiles.length === 0) return null
    const active = profiles.some((p) => p.id === parsed.active_profile_id)
      ? (parsed.active_profile_id as string)
      : profiles[0].id
    const def = profiles.some((p) => p.id === parsed.default_profile_id)
      ? (parsed.default_profile_id as string)
      : profiles[0].id
    return { profiles, active_profile_id: active, default_profile_id: def }
  } catch {
    return null
  }
}

export function saveProfilesStore(store: WorkspaceProfilesStore): void {
  try {
    if (typeof localStorage === 'undefined') return
    localStorage.setItem(PROFILES_STORAGE_KEY, JSON.stringify(store))
  } catch {
    // 隐私模式/存储已满等场景下静默降级
  }
}

export function getActiveProfile(store: WorkspaceProfilesStore | null): WorkspaceProfile | null {
  if (!store) return null
  return store.profiles.find((p) => p.id === store.active_profile_id) || store.profiles[0] || null
}

/** 读取项目上次使用的配置方案 id */
export function getProjectProfileId(projectId: string): string | null {
  try {
    if (typeof localStorage === 'undefined' || !projectId) return null
    const raw = localStorage.getItem(PROJECT_PROFILE_STORAGE_KEY)
    if (!raw) return null
    const map = JSON.parse(raw) as Record<string, string>
    return map[projectId] || null
  } catch {
    return null
  }
}

/** 记住项目使用的配置方案 */
export function setProjectProfileId(projectId: string, profileId: string): void {
  try {
    if (typeof localStorage === 'undefined' || !projectId) return
    const raw = localStorage.getItem(PROJECT_PROFILE_STORAGE_KEY)
    const map: Record<string, string> = raw ? JSON.parse(raw) : {}
    map[projectId] = profileId
    localStorage.setItem(PROJECT_PROFILE_STORAGE_KEY, JSON.stringify(map))
  } catch {
    // 忽略
  }
}

/** 读取浏览器保存的工作区配置（优先当前生效的配置方案），无效或不存在时返回 null */
export function loadStoredWorkspace(): Partial<WorkspaceConfig> | null {
  try {
    const active = getActiveProfile(loadProfilesStore())
    if (active) return active.config
    if (typeof localStorage === 'undefined') return null
    const raw = localStorage.getItem(WORKSPACE_STORAGE_KEY)
    if (!raw) return null
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    return parsed as Partial<WorkspaceConfig>
  } catch {
    return null
  }
}

/** 保存工作区配置到浏览器（同时更新当前生效的配置方案）；失败不影响页面使用 */
export function saveStoredWorkspace(config: WorkspaceConfig): void {
  try {
    if (typeof localStorage === 'undefined') return
    localStorage.setItem(WORKSPACE_STORAGE_KEY, JSON.stringify(config))
    const store = loadProfilesStore()
    if (store) {
      const next: WorkspaceProfilesStore = {
        ...store,
        profiles: store.profiles.map((p) =>
          p.id === store.active_profile_id
            ? { ...p, config, updated_at: new Date().toISOString() }
            : p,
        ),
      }
      saveProfilesStore(next)
    }
  } catch {
    // 隐私模式/存储已满等场景下静默降级
  }
}

/**
 * 合并后端配置与浏览器配置：以浏览器保存的值为准。
 *
 * 只接受后端已存在且类型一致的字段，避免旧版本或脏数据导致页面异常。
 */
export function mergeWorkspaceConfig(
  server: WorkspaceConfig,
  stored: Partial<WorkspaceConfig> | null,
): WorkspaceConfig {
  if (!stored) return server
  const merged: WorkspaceConfig = { ...server }
  if (typeof stored.active_platform === 'string') {
    merged.active_platform = stored.active_platform
  }
  for (const key of Object.keys(server) as Array<keyof WorkspaceConfig>) {
    const value = stored[key]
    if (value !== undefined && typeof value === typeof server[key]) {
      Object.assign(merged, { [key]: value })
    }
  }
  return merged
}

/** 判断两份工作区配置是否不同（用于决定是否需要同步到后端） */
export function isWorkspaceConfigChanged(a: WorkspaceConfig, b: WorkspaceConfig): boolean {
  return JSON.stringify(a) !== JSON.stringify(b)
}

/** 通知其它组件配置方案列表/当前生效方案已变化 */
export const WORKSPACE_PROFILES_EVENT = 'workspace-profiles-changed'

export function notifyProfilesChanged(): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(WORKSPACE_PROFILES_EVENT))
  }
}
