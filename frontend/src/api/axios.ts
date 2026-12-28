import axios from 'axios'
import type {
  AIConfig,
  AIAnalysis,
  LiveTerminalLogsResponse,
  TerminalLogsResponse,
  AIConnectionTestResult,
  AIModelInfo,
  AIProfileSummary,
  AIProfilesResponse,
  AISystemPromptsResponse,
  AIJudgment,
  AIReport,
  AIParseStepsResponse,
  AIParseStepsBatchResponse,
  AIRewriteStepsResponse,
  ApiMessageResponse,
  BugListItem,
  CommandPreviewCase,
  CommandPreviewResponse,
  ExecuteStartResponse,
  ExecutionLogRecord,
  ExecutionTask,
  SSHConfig,
  SSHStatus,
  TestCase,
  UploadExcelResponse,
  WorkspaceConfig,
} from '../types'

// ---- Session ID 管理（每个标签页独立） ----
const SESSION_KEY = 'test_runner_session_id'

/**
 * 生成 32 位十六进制随机字符串，兼容非安全上下文（HTTP）。
 * crypto.randomUUID() 仅在 HTTPS / localhost 可用，
 * 而本系统常通过 http://<局域网IP>:3000 访问，因此用 getRandomValues 替代。
 */
function generateHexId(): string {
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * 获取当前标签页的 session ID。
 *
 * 使用 sessionStorage（每个标签页独立），而非 localStorage（同源共享）。
 * 这样同一浏览器打开多个标签页时，每个标签页拥有独立 session，
 * 可以各自配置不同 SSH、上传不同用例、同时执行互不干扰。
 *
 * sessionStorage 特性：
 * - 刷新页面（F5）→ 保持同一 session ID（配置不丢失）
 * - 新开标签页 / 新窗口 → 分配新 session ID（独立测试）
 * - 关闭标签页 → 自动清除（后端定时清理超时 session）
 */
function getSessionId(): string {
  let id = sessionStorage.getItem(SESSION_KEY)
  if (!id) {
    id = generateHexId()
    sessionStorage.setItem(SESSION_KEY, id)
  }
  return id
}

export const sessionId = getSessionId()

// ---- Axios 实例 ----
const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
})

// 自动注入 X-Session-ID header
api.interceptors.request.use((config) => {
  config.headers['X-Session-ID'] = sessionId
  return config
})

export default api

export const uploadExcel = (file: File) => {
  const form = new FormData()
  form.append('file', file)
  return api.post<UploadExcelResponse>('/excel/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

export const getCases = (sheet?: string) =>
  api.get<TestCase[]>('/cases', { params: { sheet } })

/** 读取当前 Excel 中的 BugList统计 页（失败用例在下载结果报告时登记到该页） */
export const getBugList = () =>
  api.get<{ bug_sheet: string; bug_list: BugListItem[] }>('/buglist')

/**
 * 读取单条用例的实际执行日志。
 * 当前会话传 case_key（或路径 path），历史记录传 run_id + case_key。
 */
export const getCaseLog = (params: { path?: string; run_id?: string; case_key?: string }) =>
  api.get<{ path: string; content: string }>('/logs/content', { params })

/**
 * 读取当前执行任务的多终端实时板端日志快照。
 * 页面中途打开 / WebSocket 断线重连后，用于补齐已产生的输出。
 */
export const getLiveTerminalLogs = () =>
  api.get<LiveTerminalLogsResponse>('/logs/terminals/live')

/**
 * 读取某个已执行用例按终端保存的板端日志（执行结束后回看）。
 * 当前会话传 case_key；历史记录传 run_id + case_key。
 */
export const getTerminalLogs = (params: { path?: string; run_id?: string; case_key?: string }) =>
  api.get<TerminalLogsResponse>('/logs/terminals', { params })

/**
 * 列出历史执行日志（执行过程日志，非板端终端原始输出）。
 * 后端在每次执行开始时自动落盘，刷新页面后仍可回看。
 */
export const listExecutionLogs = (limit = 100, projectId = '') =>
  api.get<{ logs: ExecutionLogRecord[]; total: number }>('/logs/execution', {
    params: { limit, ...(projectId ? { project_id: projectId } : {}) },
  })

/** 读取一次历史执行日志的全文（按 path 或 run_id 定位） */
export const getExecutionLogContent = (params: {
  path?: string
  run_id?: string
  project_id?: string
}) => api.get<{ path: string; content: string }>('/logs/execution/content', { params })

/**
 * 读取单条用例的备注（AI 判定 + 执行日志）。
 * 格式与下载结果 Excel 的备注列一致。
 */
export const getCaseRemark = (params: { path?: string; run_id?: string; case_key?: string }) =>
  api.get<{ content: string }>('/cases/remark', { params })

/** 用例从板端下载到后端服务器的 PNG 图片 */
export interface CaseImageInfo {
  name: string
  size: number
  /** 生成该 PNG 的源 YUV 文件名（不存在时为空串） */
  source_name?: string
}

export interface CaseImagesResponse {
  case_id: string
  dir?: string
  images: CaseImageInfo[]
  message?: string
}

// 图片目录由后端按「前端 IP + 测试用例文件名 + Sheet + case_id」自动定位。
// workbook 非空时显式指定测试用例文件名（执行记录详情页用）；空则取当前会话上传的用例文件。
const caseImageParams = (sourceSheet: string, workbook: string, projectId = '') => ({
  sheet: sourceSheet,
  ...(workbook ? { workbook } : {}),
  ...(projectId ? { project_id: projectId } : {}),
})

/** 列出某条用例在后端保存的 PNG（YUV 出图结果） */
export const getCaseImages = (caseId: string, sourceSheet = '', workbook = '', projectId = '') =>
  api.get<CaseImagesResponse>('/cases/images', {
    params: { case_id: caseId, ...caseImageParams(sourceSheet, workbook, projectId) },
  })

/** 批量查询图片可用性的一条用例引用（case_key 唯一，避免跨 Sheet 同 case_id 冲突） */
export interface CaseImageAvailabilityItem {
  case_key: string
  case_id: string
  source_sheet: string
}

/** 批量查询用例目录下是否已生成 PNG（不区分 PASS/FAIL） */
export const getCaseImageAvailability = (
  cases: CaseImageAvailabilityItem[],
  workbook = '',
  projectId = '',
) =>
  api.post<{ cases: Record<string, boolean> }>('/cases/images/availability', cases, {
    params: {
      ...(workbook ? { workbook } : {}),
      ...(projectId ? { project_id: projectId } : {}),
    },
  })

/** 读取单张用例图片（带 session，返回 blob） */
export const getCaseImageBlob = (
  caseId: string,
  filename: string,
  sourceSheet = '',
  workbook = '',
  projectId = '',
) =>
  api.get<Blob>(
    `/cases/images/${encodeURIComponent(caseId)}/${encodeURIComponent(filename)}`,
    { params: caseImageParams(sourceSheet, workbook, projectId), responseType: 'blob' },
  )

/** 下载某条用例的全部 PNG 图片（后端打包为 zip 返回） */
export const downloadCaseImagesZip = (
  caseId: string,
  sourceSheet = '',
  workbook = '',
  projectId = '',
) =>
  api.get<Blob>(
    `/cases/images/${encodeURIComponent(caseId)}/download`,
    { params: caseImageParams(sourceSheet, workbook, projectId), responseType: 'blob' },
  )

/**
 * 一键下载全部图片：后端把当前前端在该用例下的所有 png / yuv / raw 打包为 zip。
 * workbook 为空时取当前会话上传的用例文件；scope='client' 时打包当前前端 IP 下的全部文件。
 */
export const downloadAllCaseImagesZip = (workbook = '', scope = '', projectId = '') =>
  api.get<Blob>('/cases/images/download-all', {
    params: {
      ...(workbook ? { workbook } : {}),
      ...(scope ? { scope } : {}),
      ...(projectId ? { project_id: projectId } : {}),
    },
    responseType: 'blob',
  })

export const selectCases = (caseKeys: string[], selected: boolean) =>
  api.post<ApiMessageResponse>('/cases/select', caseKeys, { params: { selected } })

/** 更新单条用例的测试步骤（写回后端当前会话） */
export const updateCaseSteps = (caseKey: string, testSteps: string) =>
  api.post<{ message: string; case_key: string; case: TestCase }>('/cases/update', {
    case_key: caseKey,
    test_steps: testSteps,
  })

/** 手动更新单条用例的测试状态（Pass / Fail / NT / NA / BLOCK / Review） */
export const updateCaseStatus = (caseKey: string, status: string) =>
  api.post<{ message: string; case_key: string; case: TestCase }>('/cases/update', {
    case_key: caseKey,
    status,
  })

/** 更新单条用例的预期结果（写回后端当前会话） */
export const updateCaseExpected = (caseKey: string, expectedResult: string) =>
  api.post<{ message: string; case_key: string; case: TestCase }>('/cases/update', {
    case_key: caseKey,
    expected_result: expectedResult,
  })

/** 更新单条用例的编号 / 描述（单条用例详情页使用） */
export const updateCaseInfo = (
  caseKey: string,
  patch: { case_id?: string; description?: string },
) =>
  api.post<{ message: string; case_key: string; case: TestCase }>('/cases/update', {
    case_key: caseKey,
    ...(patch.case_id !== undefined ? { new_case_id: patch.case_id } : {}),
    ...(patch.description !== undefined ? { description: patch.description } : {}),
  })

export interface TestCaseContent {
  case_key: string
  case_id: string
  test_type?: string
  requirement_id?: string
  design_method?: string
  description?: string
  prerequisites?: string
  test_steps?: string
  expected_result?: string
  priority?: string
}

/**
 * 直接下载一份测试用例 Excel：只含用例定义信息（测试步骤、预期结果、
 * 前置条件、描述等），不含执行状态、实际结果、BUG 判定、日志、测试人员
 * 与日期等执行信息；不检查用例是否有修改。
 *
 * ``cases`` 用于把界面当前展示的定义内容带到下载副本，避免本地修改尚未
 * 同步到后端时下载到旧内容。
 */
export const exportTestCases = (cases: TestCaseContent[] = []) =>
  api.post<Blob>(
    '/cases/export',
    { cases },
    { responseType: 'blob', timeout: 120000 },
  )

/** 更新单条用例的实际结果（BUG 列文本）与执行日志 */
export const updateCaseResultLog = (
  caseKey: string,
  resultText: string,
  logText?: string,
) =>
  api.post<{ message: string; case_key: string; case: TestCase }>('/cases/update', {
    case_key: caseKey,
    result_text: resultText,
    // 日志未修改时不传，避免把没有备注日志、但存在日志文件的用例清空
    ...(logText !== undefined ? { log_text: logText } : {}),
  })

/** 手动高亮选择：按行号精确匹配 */
export interface ManualEvidencePayload {
  /** 按行号选择的行标识（JSON [终端标签, 行号]） */
  lines: string[]
  /** 选中行的内容快照，供下载日志图片高亮 */
  contents: string[]
}

/** 更新单条用例手动选择的高亮行（行号为空表示恢复使用 AI 证据） */
export const updateCaseManualEvidence = (
  caseKey: string,
  payload: ManualEvidencePayload,
) =>
  api.post<{ message: string; case_key: string; case: TestCase }>('/cases/update', {
    case_key: caseKey,
    manual_evidence: payload.contents,
    manual_evidence_lines: payload.lines,
    manual_evidence_mode: 'line',
  })

/** 日志草稿箱中的单条用例日志（恢复时写回会话用例） */
export interface RestoreCaseTerminalLog {
  /** 终端标签（终端A / 终端B …；旧聚合日志为空字符串） */
  label: string
  content: string
}

export interface RestoreCaseLogItem {
  case_key?: string
  case_id?: string
  /** 用例描述：旧草稿没有 case_key 时用于区分重复的 case_id */
  description?: string
  log_text?: string
  remarks?: string
  status?: string
  /** 本次执行耗时（秒） */
  duration_seconds?: number
  actual_result?: string
  judgment?: string
  /** AI 判定证据行，用于下载日志图片时高亮 */
  ai_evidence?: string[]
  /** 手动选择的高亮行内容快照（用于下载日志图片高亮） */
  manual_evidence?: string[]
  /** 按行号选择的行标识 */
  manual_evidence_lines?: string[]
  /** 手动高亮匹配方式（content 仅用于兼容旧草稿） */
  manual_evidence_mode?: 'line' | 'content'
  /** 按终端分开的日志（与板端日志系统同一存储格式） */
  terminals?: RestoreCaseTerminalLog[]
}

/**
 * 把日志草稿恢复进后端会话。
 *
 * 重新上传用例文件后调用：日志文本写回会话用例的备注，
 * 后续下载结果时仍可附带执行日志（文字模式可保留文本）。
 */
export const restoreCaseLogs = (cases: RestoreCaseLogItem[]) =>
  api.post<{ message: string; applied: number; missing: string[] }>(
    '/cases/restore-logs',
    { cases },
  )

/**
 * 预览用例将要下发到远端的命令。
 * caseKeys 为空时后端返回当前所有已选用例。
 */
export const previewCaseCommands = (caseKeys: string[] = []) =>
  api.post<CommandPreviewResponse>('/cases/preview-commands', { case_keys: caseKeys })

/**
 * 预览一段原始步骤文本将要下发到远端的命令（说明书 / 规则示例使用）。
 */
export const previewStepCommands = (testSteps: string) =>
  api.post<CommandPreviewCase>('/steps/preview-commands', { test_steps: testSteps })

export const getSSHConfig = () => api.get<SSHConfig>('/ssh/config')
export const setSSHConfig = (config: SSHConfig) =>
  api.post<ApiMessageResponse>('/ssh/config', config)
export const getSSHStatus = () => api.get<SSHStatus>('/ssh/status')
export const testSSHConnection = (config: SSHConfig) =>
  api.post<SSHStatus>('/ssh/test', config)

export const getWorkspace = () => api.get<WorkspaceConfig>('/workspace/config')
export const setWorkspace = (config: WorkspaceConfig) =>
  api.post<ApiMessageResponse>('/workspace/config', config)

// 日志目录由后端按「前端 IP + 测试用例文件名 + Sheet + case_id」自动定位，前端无需配置路径。
// workbook 非空时显式指定测试用例文件名（执行记录详情页用）；空则取当前会话上传的用例文件。
const caseLogParams = (sourceSheet: string, workbook: string, projectId = '') => ({
  sheet: sourceSheet,
  ...(workbook ? { workbook } : {}),
  ...(projectId ? { project_id: projectId } : {}),
})

/** 检查当前前端 + 测试用例在后端是否有可下载的日志 */
export const getCaseLogAvailability = (workbook = '', projectId = '') =>
  api.get<{ available: boolean; dir: string }>('/cases/logs/availability', {
    params: {
      ...(workbook ? { workbook } : {}),
      ...(projectId ? { project_id: projectId } : {}),
    },
  })

/** 下载某条用例在后端保存的全部日志（后端打包为 zip 返回） */
export const downloadCaseLogsZip = (
  caseId: string,
  sourceSheet = '',
  workbook = '',
  path = '',
  projectId = '',
) =>
  api.get<Blob>(
    `/cases/logs/${encodeURIComponent(caseId)}/download`,
    {
      params: {
        ...caseLogParams(sourceSheet, workbook, projectId),
        ...(path ? { path } : {}),
      },
      responseType: 'blob',
    },
  )

/**
 * 一键下载全部日志：后端把当前前端在该用例下的所有日志打包为 zip。
 * workbook 为空时取当前会话上传的用例文件；scope='client' 时打包当前前端 IP 下的全部日志。
 */
export const downloadAllCaseLogsZip = (workbook = '', scope = '', projectId = '') =>
  api.get<Blob>('/cases/logs/download-all', {
    params: {
      ...(workbook ? { workbook } : {}),
      ...(scope ? { scope } : {}),
      ...(projectId ? { project_id: projectId } : {}),
    },
    responseType: 'blob',
  })

/** 读取当前执行任务摘要（断线重连后校准运行态） */
export const getCurrentExecution = () => api.get<ExecutionTask>('/execute/current')

export const startExecution = (caseIds?: string[], projectId?: string) =>
  api.post<ExecuteStartResponse>('/execute/start', {
    case_ids: caseIds || [],
    ...(projectId ? { project_id: projectId } : {}),
  })

export interface DryRunCheck {
  level: string
  message?: string
  command_preview?: string
  unresolved?: string[]
  missing?: string[]
  unknown?: string[]
}

export interface DryRunChecks {
  command?: DryRunCheck
  params?: DryRunCheck
  board_files?: DryRunCheck
}

export interface DryRunCaseRow {
  case_key: string
  case_id: string
  description: string
  bucket: 'auto' | 'unresolved' | 'hw_mismatch' | 'precheck_failed'
  status: string
  hardware_match: string
  reason: string
  keywords: string[]
  simulated_output: string
  export_status: string
  confidence: number
  checks?: DryRunChecks
  blocking?: boolean
  warnings?: string[]
}

export interface DryRunResponse {
  total: number
  auto: number
  unresolved: number
  hw_mismatch: number
  precheck_failed?: number
  blocking?: number
  warnings?: number
  summary?: { command_fail: number; placeholder_fail: number; missing_files: number }
  ok: boolean
  problems: string[]
  profile_layers: string[]
  board: string
  skipped: Array<{ path: string; reason: string }>
  rows: DryRunCaseRow[]
  profile: string
  /** 配置来源：inline = 项目界面表单里的判据，file = profile 文件 */
  profile_source?: 'inline' | 'file'
  keyword_threshold: number
}

/**
 * Phase 5：dry-run。不连板，用假 SSH 跑完整判定链，
 * 返回契约检查报告（多少条可自动 / unresolved / hw mismatch）。
 */
export const dryRunExecution = (caseIds?: string[], projectId?: string) =>
  api.post<DryRunResponse>('/execute/dry-run', {
    case_ids: caseIds || [],
    ...(projectId ? { project_id: projectId } : {}),
  }, { timeout: 60000 })

/**
 * 下载结果 Excel（备注列始终附带实际执行日志）。
 * regenerateStats=true 时由 AI 重新生成「数据统计」页内容，耗时较长；
 * false 时保留工作簿中已有的统计页内容。
 * sheets 非空时只更新这些用例表的结果，其它工作表保留工作簿原有内容。
 * caseKeys 非空时只覆盖这些用例（case_key）的行，其它用例 / 工作表 /
 * 数据统计页 / BugList 全部保留原内容；此时忽略 sheets。
 * progressToken 用于接收后端通过 WebSocket 推送的逐用例导出进度。
 */
export const downloadResults = (
  regenerateStats = true,
  sheets?: string[],
  progressToken?: string,
  caseKeys?: string[],
) =>
  api.get<Blob>('/download/results', {
    responseType: 'blob',
    params: {
      regenerate_stats: regenerateStats,
      ...(sheets && sheets.length > 0 ? { sheets } : {}),
      ...(caseKeys && caseKeys.length > 0 ? { case_keys: caseKeys } : {}),
      ...(progressToken ? { progress_token: progressToken } : {}),
    },
    // FastAPI 的 List[str] 查询参数需要重复 key（sheets=a&sheets=b）；
    // axios 默认会序列化成 sheets[]=a，这里关闭数组方括号
    paramsSerializer: { indexes: null },
    // 下载时后端会等待 AI 填写「数据统计」页（最长 120s）并嵌入日志/用例图片，
    // 默认 30s 会先于后端超时中断，这里放宽到 180s
    timeout: 180000,
  })

export const pushFileToBoard = (file: File, remotePath: string) => {
  const form = new FormData()
  form.append('file', file)
  return api.post<{ message: string; remote_path: string }>('/files/push', form, {
    params: { remote_path: remotePath },
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120000,
  })
}

export const pushLocalToBoard = (localPath: string, remotePath: string) =>
  api.post<{ message: string; remote_path: string }>('/files/push-local', {
    local_path: localPath,
    remote_path: remotePath,
  }, { timeout: 300000 })

// ---- 目录树扫描 / 批量推送 ----

export interface PushScanNode {
  name: string
  path: string
  rel: string
  is_dir: boolean
  size?: number
  ext?: string
  children?: PushScanNode[]
}

export interface PushScanResult {
  root_path: string
  /** 扫描到的全部文件后缀（供前端筛选） */
  extensions: string[]
  tree: PushScanNode
  matched_count: number
  truncated: boolean
}

export interface PushTreeItemPayload {
  local_path: string
  remote_path: string
  use_sudo: boolean
}

export interface PushTreeItemResult {
  local_path: string
  remote_path: string
  ok: boolean
  message: string
}

export interface PushTreeResult {
  message: string
  success_count: number
  fail_count: number
  results: PushTreeItemResult[]
}

/** 扫描 PC 本地路径，按后缀过滤后返回文件树 */
export const scanLocalTree = (rootPath: string, extensions: string[]) =>
  api.post<PushScanResult>('/files/scan-tree', {
    root_path: rootPath,
    extensions,
  }, { timeout: 120000 })

/** 按树中选中的文件批量推送到各自的板端路径 */
export const pushTreeToBoard = (
  items: PushTreeItemPayload[],
  boardType: 'linux' | 'qnx',
  tmpDir: string,
) => api.post<PushTreeResult>('/files/push-tree', {
  items,
  board_type: boardType,
  tmp_dir: tmpDir,
}, { timeout: 900000 })

// ---- AI 功能 API ----
export const getAIConfig = () => api.get<AIConfig>('/ai/config')
export const setAIConfig = (config: Partial<AIConfig>) =>
  api.post<ApiMessageResponse>('/ai/config', config)
/** 获取所有 AI 功能的系统提示词元数据与内置默认提示词 */
export const listAISystemPrompts = () =>
  api.get<AISystemPromptsResponse>('/ai/prompts')
/** 保存系统提示词（仅更新提示词，保留当前方案的其他 AI 配置） */
export const setAISystemPrompts = (prompts: Record<string, string>) =>
  api.put<{ message: string; ai_system_prompts: Record<string, string> }>(
    '/ai/prompts',
    { prompts },
  )
// ---- AI 配置方案 ----
export const listAIProfiles = () => api.get<AIProfilesResponse>('/ai/profiles')
export const createAIProfile = (name: string, config?: Partial<AIConfig>) =>
  api.post<{ message: string; profile: AIProfileSummary }>('/ai/profiles', { name, config })
export const activateAIProfile = (id: string) =>
  api.post<{ message: string; profile: AIProfileSummary }>(`/ai/profiles/${id}/activate`)
export const deleteAIProfile = (id: string) =>
  api.delete<{ message: string; active_id: string | null }>(`/ai/profiles/${id}`)
export const testAIConnection = () =>
  api.post<AIConnectionTestResult>('/ai/test')
/** 按接入地址查询可用模型；查询失败返回空列表 */
export const listAIModels = (payload: {
  ai_protocol?: string
  ai_base_url?: string
  ai_api_key?: string
}) => api.post<{ models: AIModelInfo[] }>('/ai/models', payload, { timeout: 20000 })
export const analyzeFailure = (caseId: string, force = false) =>
  api.post<{ analysis: AIAnalysis }>('/ai/analyze', { case_id: caseId, force }, { timeout: 180000 })

export interface AnalyzeStreamHandlers {
  /** 思考型模型的推理过程增量 */
  onThinking?: (text: string) => void
  /** 收到增量文本（模型原始 JSON 输出片段） */
  onDelta?: (text: string) => void
  /** 流结束且解析成功 */
  onDone: (analysis: AIAnalysis) => void
  /** 流式调用失败 */
  onError: (message: string) => void
}

/**
 * AI 失败分析（SSE 流式）。
 *
 * 使用 fetch + ReadableStream 读取后端事件流，边接收边回调，
 * 避免长时间无响应以及网关/代理超时。
 */
export async function analyzeFailureStream(
  caseId: string,
  force: boolean,
  handlers: AnalyzeStreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let resp: Response
  try {
    resp = await fetch('/api/ai/analyze/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Session-ID': sessionId,
      },
      body: JSON.stringify({ case_id: caseId, force }),
      signal,
    })
  } catch (err: any) {
    if (err?.name === 'AbortError') return
    handlers.onError(err?.message || '分析请求失败')
    return
  }

  if (!resp.ok) {
    let detail = `分析请求失败 (HTTP ${resp.status})`
    try {
      const data = await resp.json()
      if (data?.detail) detail = data.detail
    } catch {
      // 响应体不是 JSON，保留默认消息
    }
    handlers.onError(detail)
    return
  }

  if (!resp.body) {
    handlers.onError('当前浏览器不支持流式读取')
    return
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let settled = false

  const handleLine = (line: string) => {
    if (!line.startsWith('data:') || settled) return
    const payload = line.slice(5).trim()
    if (!payload) return
    let event: any
    try {
      event = JSON.parse(payload)
    } catch {
      return
    }
    if (event.type === 'thinking') {
      handlers.onThinking?.(event.text || '')
    } else if (event.type === 'delta') {
      handlers.onDelta?.(event.text || '')
    } else if (event.type === 'done') {
      settled = true
      handlers.onDone(event.analysis)
    } else if (event.type === 'error') {
      settled = true
      handlers.onError(event.message || 'AI 分析失败')
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let idx = buffer.indexOf('\n\n')
      while (idx >= 0) {
        const block = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        block.split('\n').forEach(handleLine)
        idx = buffer.indexOf('\n\n')
      }
    }
    buffer += decoder.decode()
    if (buffer) buffer.split('\n').forEach(handleLine)
  } catch (err: any) {
    if (err?.name === 'AbortError') return
    if (!settled) handlers.onError(err?.message || '流式连接中断')
    return
  }

  if (!settled) handlers.onError('连接中断，未收到完整分析结果')
}

export const analyzeAllFailures = () =>
  api.post<{ analyses: AIAnalysis[]; total: number; analyzed: number }>('/ai/analyze-all', {}, { timeout: 300000 })
export const generateReport = (format: string = 'markdown') =>
  api.post<AIReport>('/ai/report', { format }, { timeout: 120000 })
export interface AIJudgeResultResponse {
  judgment: AIJudgment
  /** 判定后用例字段补丁（状态 / AI 详情 / BUG 列 / 备注） */
  case_patch?: Partial<TestCase>
  /** 是否已写回结果 Excel */
  excel_updated?: boolean
}

export const aiJudgeResult = (caseId: string) =>
  api.post<AIJudgeResultResponse>('/ai/judge', { case_id: caseId }, { timeout: 180000 })

// ---- AI 步骤解析 API ----
export const aiParseSteps = (data: {
  step_text: string
  context?: string
  case_id?: string
  force_ai?: boolean
}) =>
  api.post<AIParseStepsResponse>('/ai/parse-steps', data, { timeout: 60000 })

/** AI 重写测试步骤：返回原文 / 改写文 / 规则识别校验，由前端展示 diff 后人工确认 */
export const aiRewriteSteps = (data: {
  step_text: string
  context?: string
  case_id?: string
  force_ai?: boolean
}) =>
  api.post<AIRewriteStepsResponse>('/ai/rewrite-steps', data, { timeout: 120000 })
export const aiParseStepsBatch = (caseIds?: string[]) =>
  api.post<AIParseStepsBatchResponse>('/ai/parse-steps-batch', { case_ids: caseIds || [] }, { timeout: 300000 })

// ---- 文件清理配置 API ----
export interface CleanupConfig {
  enabled: boolean
  retention_days: number
  check_interval_hours: number
}

export interface CleanupStats {
  total_files: number
  total_size_mb: number
  session_count: number
  config: CleanupConfig
}

export const getCleanupConfig = () =>
  api.get<CleanupConfig>('/cleanup/config')
export const setCleanupConfig = (config: CleanupConfig) =>
  api.post<ApiMessageResponse>('/cleanup/config', config)
export const getCleanupStats = () =>
  api.get<CleanupStats>('/cleanup/stats')
export const runCleanupNow = () =>
  api.post<{ message: string; removed: number }>('/cleanup/run')