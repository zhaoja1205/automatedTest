import api from './axios'

/** 单个校验问题：error 阻断，warning 仅提示 */
export interface ProfileIssue {
  level: 'error' | 'warning' | 'info'
  code: string
  message: string
  path: string
}

export interface ProfileValidation {
  ok: boolean
  layer: string
  name: string
  issues: ProfileIssue[]
  data?: Record<string, unknown> | null
}

export interface ProfileListResponse {
  defaults: string | null
  projects: string[]
  boards: string[]
  known_oracles: string[]
}

export interface ProfileFileResponse {
  path: string
  layer: string
  name: string
  content: string
  validation: ProfileValidation
}

export interface ProfileResolveResponse {
  layers: string[]
  merged: Record<string, any>
  /** 叶子键路径 → 来源层文件 */
  origins: Record<string, string>
  skipped: Array<{ path: string; reason: string }>
  project_id?: string
  profile?: string
  board?: string
}

/** 列出三层 profile（只读） */
export const listProfiles = () => api.get<ProfileListResponse>('/profiles')

/** 读单个 profile 原文 + 校验结果（layer/path 各自一段，如 projects / chery.yaml） */
export const getProfile = (path: string) =>
  api.get<ProfileFileResponse>(`/profiles/${path}`, { timeout: 15000 })

/** 重新校验单个 profile */
export const validateProfile = (path: string) =>
  api.post<ProfileValidation>(`/profiles/${path}/validate`, null, { timeout: 15000 })

/** 按项目合并预览生效配置（project_id 为空则只看 defaults） */
export const resolveProfile = (projectId = '') =>
  api.get<ProfileResolveResponse>('/profiles/resolve', {
    params: { project_id: projectId },
  })

export interface BoardImportResponse {
  path: string
  overwritten: boolean
  validation: ProfileValidation
  data: Record<string, unknown>
}

/**
 * 导入参考 skill 格式的板卡 yaml（board:/middle:/components: 包裹），
 * 后端规范化为 boards/<name>.yaml。目标已存在且 overwrite=false 时 409。
 */
export const importBoardProfile = (name: string, file: File, overwrite = false) => {
  const form = new FormData()
  form.append('file', file)
  return api.post<BoardImportResponse>(
    `/profiles/boards/${encodeURIComponent(name)}/import-board-profile`,
    form,
    {
      params: { overwrite },
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 30000,
    },
  )
}

/** 板端 / 跳板机凭据来源：board=板卡 profile，ssh=SSH 配置，default=内置默认 */
export type CredentialSource = 'board' | 'ssh' | 'default'

export interface MiddleCredentials {
  host: string
  host_source: CredentialSource
  port: number
  username: string
  password: string
  password_source: CredentialSource
  dir: string
  txt_dir: string
}

export interface BoardCredentials {
  host: string
  host_source: CredentialSource
  port: number
  port_source: CredentialSource
  username: string
  password: string
  password_source: CredentialSource
  board_name: string
  board_type: string
  workdir: string
  platform_config: string
  board: Record<string, unknown>
  middle_feature_enabled: boolean
  middle: MiddleCredentials | null
  project_id?: string
  profile?: string
  board_profile?: string
}

/** 预览项目的实际连接凭据（板卡 profile 优先，空则回落当前会话 SSH 配置） */
export const resolveCredentials = (projectId: string) =>
  api.get<BoardCredentials>('/profiles/credentials', {
    params: { project_id: projectId },
  })
