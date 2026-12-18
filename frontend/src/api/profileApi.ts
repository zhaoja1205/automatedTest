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

/** 某个 profile 键是否真正被执行器读取 */
export interface ProfileKeyUsage {
  /** true = 进了执行链路；false = 改了不生效 */
  applied: boolean
  /** 生效方式，或未生效的具体原因 */
  hint: string
}

export interface ProfileConsumption {
  total: number
  applied: number
  not_applied: number
  /** 顶层键 → 该键下所有未生效的叶子路径 */
  groups: Record<string, string[]>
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
  /** 生效/未生效汇总 */
  consumption?: ProfileConsumption
  /** 叶子键路径 → 是否生效 + 原因 */
  keys?: Record<string, ProfileKeyUsage>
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

// ---------------------------------------------------------------------------
// Phase 3：生成草稿 / 探测回填（产物只进 runtime/profiles/_drafts/）
// ---------------------------------------------------------------------------

export interface ProfileGenerateRequest {
  platform_path?: string
  platform?: Record<string, unknown>
  name?: string
  host?: string
  workdir?: string
  layer?: 'boards' | 'projects'
  case_files?: string[]
  save?: boolean
}

export interface CriterionDraft {
  criterion_mapping: Record<string, Record<string, unknown>>
  case_counts: Record<string, number>
  total_cases: number
  warnings: string[]
  needs_review: boolean
}

export interface DraftRef {
  path: string
  name: string
}

export interface ProfileGenerateResponse {
  skeleton: Record<string, any>
  criteria: CriterionDraft
  pending_fields: string[]
  draft?: DraftRef
}

/** 平台 JSON → 板卡骨架 + 用例库 → criterion_mapping 草稿 */
export const generateProfileDraft = (payload: ProfileGenerateRequest) =>
  api.post<ProfileGenerateResponse>('/profiles/generate', payload, { timeout: 60000 })

export interface MaskPositionResult {
  status: 'usable' | 'unavailable'
  note: string
  probed_at?: string
  command?: string
}

export interface ProfileProbeRequest {
  skeleton?: Record<string, unknown>
  platform_path?: string
  stream_cmd: string
  positions?: number[]
  name?: string
  save?: boolean
}

export interface ProfileProbeResponse {
  skeleton?: Record<string, any>
  usable_mask_positions: number[]
  mask_positions: Record<string, MaskPositionResult>
  pending_fields: string[]
  probe: {
    probed_at: string
    stream_cmd: string
    usable: number[]
    unavailable: number[]
    detected: string[]
  }
  draft?: DraftRef
}

/** 连板逐位探测 mask 可用性，回填 ★ 字段（采集，非生成） */
export const probeProfileBoard = (payload: ProfileProbeRequest) =>
  api.post<ProfileProbeResponse>('/profiles/probe', payload, { timeout: 180000 })

export interface ThresholdSuggestion {
  criterion: string
  key: string
  current?: number
  proposed: number
  sample_count: number
  reason: string
  confidence: string
  source?: 'ai' | 'heuristic'
}

export interface ProfileTuneRequest {
  run_ids?: string[]
  limit?: number
  chapter?: string
  criterion_mapping?: Record<string, unknown>
  use_ai?: boolean
  name?: string
  save?: boolean
}

export interface ProfileTuneResponse {
  source: 'ai' | 'heuristic'
  note: string
  sample_count: number
  result_count: number
  samples: Array<{
    case_id: string
    status: string
    expected_result: string
    actual_result: string
    noise_reason: string
    match_reason: string
  }>
  suggestions: ThresholdSuggestion[]
  needs_review: boolean
  run_ids: string[]
  ai_model?: string
  draft?: DraftRef
}

/**
 * 从历史执行记录筛环境噪音 Fail，给出 threshold / tolerance 建议。
 * AI 不可用时后端自动回退为本地统计（source = heuristic）。
 */
export const tuneProfileThresholds = (payload: ProfileTuneRequest) =>
  api.post<ProfileTuneResponse>('/profiles/tune', payload, { timeout: 120000 })

// ---------------------------------------------------------------------------
// Phase 6：差异表单 / 单文件导出 / 项目 skill 包导入
// ---------------------------------------------------------------------------

/** 一个差异项 = 一个业务问题 + 它写到哪 */
export interface ProfileDiffField {
  key: string
  path: string
  label: string
  /** percent 界面填 0~100，写盘 /100；duration 填秒；number 原样 */
  kind: 'number' | 'duration' | 'percent' | 'select' | 'text'
  group: string
  unit?: string
  help?: string
}

export interface ProfileDiffIssue {
  code: string
  path: string
  message: string
}

export interface ProfileDiffDraftRequest {
  answers: Record<string, string | number | null>
  name?: string
  team?: string
  save?: boolean
}

export interface ProfileDiffDraftResponse {
  overrides: Record<string, any>
  draft_data: Record<string, any>
  pending_fields: string[]
  issues: ProfileDiffIssue[]
  draft?: DraftRef
}

/** 差异表单字段：把 profile 键路径翻译成业务问题 */
export const listProfileDiffFields = () =>
  api.get<{ fields: ProfileDiffField[] }>('/profiles/diff-fields', { timeout: 15000 })

/** 业务回答 → 项目 profile 草稿（只落 _drafts/） */
export const buildProfileDiffDraft = (payload: ProfileDiffDraftRequest) =>
  api.post<ProfileDiffDraftResponse>('/profiles/diff-draft', payload, { timeout: 30000 })

export interface ProfileExportResponse {
  profile: Record<string, any>
  layers: string[]
  skipped: Array<{ path: string; reason: string }>
  draft?: DraftRef
}

/** 三层合并结果 → 自包含单文件 profile */
export const exportProfile = (projectId = '', writeDraft = false) =>
  api.get<ProfileExportResponse>('/profiles/export', {
    params: { project_id: projectId, write_draft: writeDraft },
    timeout: 30000,
  })

export interface ProfileSkillImportRequest {
  path: string
  name?: string
  write_board?: boolean
  save?: boolean
}

export interface ProfileSkillImportResponse {
  name: string
  board: Record<string, any> | null
  project: Record<string, any>
  pending_fields: string[]
  warnings: string[]
  draft?: DraftRef
  board_draft?: DraftRef
}

/** 项目 skill 包目录 → 项目 profile 草稿（物理事实缺失只登记不编造） */
export const importProjectSkill = (payload: ProfileSkillImportRequest) =>
  api.post<ProfileSkillImportResponse>('/profiles/import-project-skill', payload,
    { timeout: 60000 })

// ---------------------------------------------------------------------------
// AI 起草：自然语言 → 项目 profile 草稿（只填已认识的键，物理事实留 ★）
// ---------------------------------------------------------------------------

export interface ProfileAIGenerateRequest {
  description?: string
  /** 平台导出的 JSON 文件路径（可选） */
  files?: string[]
  /** 用例列表（前端解析好的） */
  cases?: Array<Record<string, unknown>>
  /** 用例文件路径（可选，后端读） */
  case_files?: string[]
  platform?: Record<string, unknown>
  platform_path?: string
  name?: string
  host?: string
  layer?: 'boards' | 'projects'
  save?: boolean
  /** false = 只出确定性骨架，不调模型 */
  use_ai?: boolean
}

export interface ProfileAIGenerateResponse {
  draft_data: Record<string, any>
  pending_fields: string[]
  /** AI 写出来但不在白名单里的键，已在写盘前丢弃 */
  dropped_keys: string[]
  ai: {
    used: boolean
    model?: string
    tokens?: number
    error?: string
    notes?: string
  }
  criterion_summary?: Record<string, any>
  validation?: ProfileValidation & {
    issues: ProfileDiffIssue[]
  }
  saved?: DraftRef
  save_error?: string
}

/** 自然语言描述 + 平台/用例资料 → 项目 profile 草稿（AI 不可用则只出骨架） */
export const aiGenerateProfile = (payload: ProfileAIGenerateRequest) =>
  api.post<ProfileAIGenerateResponse>('/profiles/ai-generate', payload,
    { timeout: 180000 })
