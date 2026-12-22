/**
 * 平台模板配置向导（方案 §2 / §6）。
 *
 * 5 步：基本信息 → 测试范围 → 关键字与判定 → 预期产物 → 生成预览。
 * 用户只填中文表单字段，工具生成 board / criteria / defaults / case_templates，
 * 第 5 步展示人话摘要 + 待实测字段提醒 + 可折叠 JSON 预览（只读，可切换编辑）。
 *
 * 说明：当前后端 /api/platforms/generate 尚未落地，预览先由前端规则生成
 * （与方案 §3 映射一致）；后端接口就绪后替换为接口返回即可。
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Alert, Button, Card, Checkbox, Collapse, Divider, Input, InputNumber,
  Select, Space, Steps, Switch, Tabs, Tag, Tooltip, Typography, message,
} from 'antd'
import {
  ArrowLeftOutlined, CheckCircleOutlined, EyeOutlined, QuestionCircleOutlined,
  RobotOutlined, ThunderboltOutlined,
} from '@ant-design/icons'
import {
  generatePlatform, generatePlatformDraft, getPlatformSchema,
  type PlatformSchemaResponse, type PlatformTemplate,
} from '../api/projectApi'

const { Text, Paragraph } = Typography
const { TextArea } = Input

const PENDING = '<★需实测>'
const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/

// 常见关键字快捷标签（方案 §6.2）
const PASS_KEYWORD_PRESETS = ['stream ok', 'fps', 'version', 'init ok', 'success', 'started', 'done']
const FAIL_KEYWORD_PRESETS = ['error', 'timeout', 'fail', 'failed', 'assert', 'panic', 'segfault']

// 测试范围 → 用例模板分类
const SCOPE_OPTIONS: Array<{ value: string; label: string; category: string; tplName: string; focusHint: string }> = [
  { value: 'functional', label: '功能测试', category: 'functional', tplName: '默认功能测试模板', focusHint: '如：起流 30fps、mask 位 3' },
  { value: 'performance', label: '性能测试', category: 'performance', tplName: '性能测试模板', focusHint: '如：FPS ≥ 25、CPU 占用' },
  { value: 'exception', label: '异常 / 故障注入', category: 'exception', tplName: '异常故障注入模板', focusHint: '如：拔线、超时重连' },
  { value: 'stability', label: '长稳测试', category: 'stability', tplName: '长稳测试模板', focusHint: '如：连续运行 2 小时无 error' },
  { value: 'boot', label: '启动 / 起流', category: 'boot', tplName: '启动起流测试模板', focusHint: '如：上电到起流 ≤ 10s' },
  { value: 'other', label: '其他', category: 'other', tplName: '自定义测试模板', focusHint: '自定义关注点' },
]

// 判定方式（对应 profile_schema.KNOWN_CRITERION_TYPES）
const METHOD_OPTIONS: Array<{ value: string; label: string; hint: string }> = [
  { value: 'log_keyword_present', label: '关键字出现', hint: '日志中出现通过关键字' },
  { value: 'log_keyword_absent', label: '关键字不出现', hint: '日志中不出现失败关键字' },
  { value: 'return_code_zero', label: '返回码 = 0', hint: '命令/程序返回码为 0' },
  { value: 'file_exists_yuv', label: '文件存在', hint: '生成 YUV/PNG/日志等产物' },
  { value: 'long_run_no_error', label: '时长 / 长稳', hint: '持续运行至少指定秒数且无错误' },
  { value: 'loop_no_error', label: '循环', hint: '多轮循环执行无错误' },
  { value: 'numeric_fps', label: '数值（如 FPS）', hint: '数值达到阈值，如 FPS ≥ 25' },
]

const ARTIFACT_OPTIONS: Array<{ value: string; label: string; hint: string }> = [
  { value: 'image', label: 'YUV / PNG 图片', hint: '产出图像文件' },
  { value: 'log', label: '日志文件', hint: '产出日志文件' },
  { value: 'return_code', label: '返回码 = 0', hint: '命令返回码为 0' },
  { value: 'numeric', label: 'FPS / 数值', hint: '产出可判定的数值指标' },
]

export interface WizardForm {
  name: string
  description: string
  boardName: string
  boardType: string
  connectionType: string
  host: string
  port: number | null
  user: string
  workdir: string
  password: string
  deserializer: string
  serializer: string
  power: string
  sensors: string[]
  scopes: string[]
  scopeFocus: Record<string, string>
  templates: string[]
  passKeywords: string[]
  failKeywords: string[]
  methods: string[]
  keywordThreshold: number | null
  customCriteria: string[]
  artifacts: string[]
  artifactDir: string
  filePattern: string
  minCount: number | null
  timeout: number | null
  minDuration: number | null
  fpsMin: number | null
  tolerance: number | null
}

export interface GeneratedPlatform {
  board: Record<string, any>
  criteria: Record<string, any>
  defaults: Record<string, any>
  case_templates: Array<Record<string, any>>
  pending_fields: string[]
  issues: Array<{ level: string; message: string }>
  summary: { lines: string[] }
}

export interface WizardSavePayload {
  name: string
  description: string
  board: Record<string, any>
  criteria: Record<string, any>
  defaults: Record<string, any>
  case_templates: Array<Record<string, any>>
}

function emptyForm(): WizardForm {
  return {
    name: '',
    description: '',
    boardName: '',
    boardType: 'linux',
    connectionType: 'ssh',
    host: '',
    port: 22,
    user: '',
    workdir: '',
    password: '',
    deserializer: '',
    serializer: '',
    power: '',
    sensors: [],
    scopes: ['functional'],
    scopeFocus: {},
    templates: ['functional'],
    passKeywords: [],
    failKeywords: [],
    methods: ['log_keyword_present', 'log_keyword_absent', 'return_code_zero'],
    keywordThreshold: 0.8,
    customCriteria: [],
    artifacts: ['return_code'],
    artifactDir: '',
    filePattern: '',
    minCount: 1,
    timeout: 600,
    minDuration: null,
    fpsMin: null,
    tolerance: 0.05,
  }
}

/** 从已有平台模板反填向导表单（缺失字段留空）。 */
export function formFromPlatform(p: PlatformTemplate): WizardForm {
  const base = emptyForm()
  const board: any = p.board || {}
  const conn: any = board.connection || {}
  const comps: any = board.components || {}
  const criteria: any = p.criteria || {}
  const oracles: any = criteria.oracles || {}
  const mapping: any = criteria.criterion_mapping || {}
  const defaults: any = p.defaults || {}

  const sensorsRaw = comps.sensors_available ?? board.sensors
  const sensors = Array.isArray(sensorsRaw) ? sensorsRaw.filter((s: any) => typeof s === 'string' && s !== PENDING) : []

  const passKw = Array.isArray(oracles?.keyword?.keywords) ? oracles.keyword.keywords : []
  const failKw = Array.isArray(oracles?.absent?.keywords) ? oracles.absent.keywords : []

  const templates = Array.isArray(p.case_templates) ? p.case_templates : []
  const scopes = Array.from(new Set(templates.map((t) => String(t.category || '')).filter(Boolean)))
  const focus: Record<string, string> = {}
  for (const t of templates) {
    const params = t.params && typeof t.params === 'object' ? Object.entries(t.params as Record<string, unknown>) : []
    if (params.length) {
      focus[String(t.category || '')] = params.map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join('；')
    }
  }

  const methods: string[] = []
  if (passKw.length || mapping.log_keyword_present) methods.push('log_keyword_present')
  if (failKw.length || mapping.log_keyword_absent) methods.push('log_keyword_absent')
  if (oracles.return_code || mapping.return_code_zero) methods.push('return_code_zero')
  if (oracles.file || mapping.file_exists_yuv) methods.push('file_exists_yuv')
  if (mapping.long_run_no_error) methods.push('long_run_no_error')
  if (oracles.loop || mapping.loop_no_error) methods.push('loop_no_error')
  if (oracles.numeric || mapping.numeric_fps) methods.push('numeric_fps')

  const artifacts: string[] = []
  if (oracles.file || mapping.file_exists_yuv) {
    const exts = (oracles.file?.ext ?? mapping.file_exists_yuv?.ext ?? []) as unknown
    const extList = Array.isArray(exts) ? exts.map(String) : []
    if (extList.some((e) => e.includes('yuv') || e.includes('png'))) artifacts.push('image')
    if (extList.some((e) => e.includes('log'))) artifacts.push('log')
    if (!artifacts.length) artifacts.push('image')
  }
  if (oracles.return_code || mapping.return_code_zero) artifacts.push('return_code')
  if (oracles.numeric || mapping.numeric_fps) artifacts.push('numeric')

  return {
    ...base,
    name: p.name || '',
    description: p.description || '',
    boardName: board.name && board.name !== PENDING ? String(board.name) : '',
    boardType: board.board_type || 'linux',
    connectionType: conn.type || 'ssh',
    host: (conn.host || board.host || defaults.ssh_host || '') === PENDING ? '' : String(conn.host || board.host || defaults.ssh_host || ''),
    port: Number(conn.port ?? board.port ?? 22) || 22,
    user: String(conn.user || board.user || board.username || ''),
    workdir: board.workdir && board.workdir !== PENDING ? String(board.workdir) : '',
    password: String(board.password || conn.password || ''),
    deserializer: String(comps.deserializer || ''),
    serializer: String(comps.serializer || ''),
    power: String(comps.power || ''),
    sensors,
    scopes: scopes.length ? scopes : base.scopes,
    scopeFocus: focus,
    templates: templates.length ? templates.map((t) => String(t.category || 'functional')) : base.templates,
    passKeywords: passKw.map(String),
    failKeywords: failKw.map(String),
    methods: methods.length ? methods : base.methods,
    keywordThreshold: typeof oracles?.keyword?.threshold === 'number' ? oracles.keyword.threshold : base.keywordThreshold,
    customCriteria: [],
    artifacts: artifacts.length ? artifacts : base.artifacts,
    artifactDir: String(oracles.file?.path || ''),
    filePattern: String(oracles.file?.pattern || ''),
    minCount: typeof oracles.file?.min_count === 'number' ? oracles.file.min_count : base.minCount,
    timeout: typeof defaults.timeout === 'number' ? defaults.timeout : base.timeout,
    minDuration: typeof oracles.duration?.min_seconds === 'number' ? oracles.duration.min_seconds : base.minDuration,
    fpsMin: typeof oracles.numeric?.stable_min === 'number' ? oracles.numeric.stable_min : base.fpsMin,
    tolerance: typeof oracles.numeric?.tolerance === 'number' ? oracles.numeric.tolerance : base.tolerance,
  }
}

/** 规则生成（方案 §3 映射，前端预览版）。 */
export function buildPlatform(form: WizardForm): GeneratedPlatform {
  const pending: string[] = []
  const issues: Array<{ level: string; message: string }> = []

  // ---- board ----
  const host = form.host.trim()
  if (!host) pending.push('board.connection.host')
  const workdir = form.workdir.trim()
  if (!workdir) pending.push('board.workdir')
  const boardName = form.boardName.trim()
  if (!boardName) pending.push('board.name')

  const sensorsAvailable = form.sensors.filter((s) => s.trim())
  if (!sensorsAvailable.length) pending.push('board.components.sensors_available')

  const connection: Record<string, any> = {
    type: form.connectionType || 'ssh',
    host: host || PENDING,
    port: form.port ?? 22,
  }
  if (form.user.trim()) connection.user = form.user.trim()

  const board: Record<string, any> = {
    name: boardName || PENDING,
    board_type: form.boardType || 'linux',
    connection,
    user: form.user.trim() || undefined,
    workdir: workdir || PENDING,
    components: {
      deserializer: form.deserializer.trim() || undefined,
      serializer: form.serializer.trim() || undefined,
      power: form.power.trim() || undefined,
      sensors_available: sensorsAvailable.length ? sensorsAvailable : PENDING,
    },
    usable_mask_positions: PENDING,
    mask_positions: '',
  }
  if (form.password) board.password = form.password
  // 去掉 undefined 字段
  for (const k of Object.keys(board)) if (board[k] === undefined) delete board[k]
  for (const k of Object.keys(board.components)) if (board.components[k] === undefined) delete board.components[k]
  pending.push('board.usable_mask_positions', 'board.mask_positions')

  // ---- criteria ----
  const oracles: Record<string, any> = {}
  const mapping: Record<string, any> = {}
  const hints: Record<string, any> = {}
  const methods = new Set(form.methods)

  const passKw = form.passKeywords.map((s) => s.trim()).filter(Boolean)
  const failKw = form.failKeywords.map((s) => s.trim()).filter(Boolean)

  if (methods.has('log_keyword_present') || passKw.length) {
    if (!methods.has('log_keyword_present')) {
      issues.push({ level: 'warning', message: '已填写通过关键字，自动勾选「关键字出现」判定' })
      methods.add('log_keyword_present')
    }
    if (passKw.length) {
      const threshold = form.keywordThreshold ?? 0.8
      oracles.keyword = { keywords: passKw, threshold }
      mapping.log_keyword_present = { oracle: 'keyword', keywords: passKw, threshold }
      hints.pass_keywords = passKw
    } else {
      issues.push({ level: 'warning', message: '已勾选「关键字出现」但未填写通过关键字' })
    }
  }
  if (methods.has('log_keyword_absent') || failKw.length) {
    if (!methods.has('log_keyword_absent')) {
      issues.push({ level: 'warning', message: '已填写失败关键字，自动勾选「关键字不出现」判定' })
      methods.add('log_keyword_absent')
    }
    if (failKw.length) {
      oracles.absent = { keywords: failKw }
      mapping.log_keyword_absent = { oracle: 'absent', keywords: failKw }
      hints.fail_keywords = failKw
    } else {
      issues.push({ level: 'warning', message: '已勾选「关键字不出现」但未填写失败关键字' })
    }
  }
  if (methods.has('return_code_zero') || form.artifacts.includes('return_code')) {
    oracles.return_code = { expected: 0 }
    mapping.return_code_zero = { oracle: 'return_code', expected: 0 }
  }
  if (methods.has('file_exists_yuv') || form.artifacts.includes('image') || form.artifacts.includes('log')) {
    const exts: string[] = []
    if (form.artifacts.includes('image')) exts.push('yuv', 'png')
    if (form.artifacts.includes('log')) exts.push('log')
    if (!exts.length) exts.push('yuv', 'png')
    const fileSpec: Record<string, any> = { ext: exts, min_count: form.minCount ?? 1 }
    if (form.artifactDir.trim()) fileSpec.path = form.artifactDir.trim()
    else pending.push('oracles.file.path')
    if (form.filePattern.trim()) fileSpec.pattern = form.filePattern.trim()
    oracles.file = fileSpec
    mapping.file_exists_yuv = { oracle: 'file', ext: exts, min_count: form.minCount ?? 1 }
  }
  if (methods.has('long_run_no_error')) {
    const minSeconds = form.minDuration ?? 0
    oracles.duration = { min_seconds: minSeconds }
    mapping.long_run_no_error = { oracle: 'duration', min_seconds: minSeconds }
  }
  if (methods.has('loop_no_error')) {
    oracles.loop = { min_rounds: 1 }
    mapping.loop_no_error = { oracle: 'loop' }
  }
  if (methods.has('numeric_fps') || form.artifacts.includes('numeric')) {
    const fpsMin = form.fpsMin
    if (fpsMin === null || fpsMin === undefined) pending.push('oracles.numeric.stable_min')
    oracles.numeric = {
      stable_min: fpsMin ?? PENDING,
      tolerance: form.tolerance ?? 0.05,
    }
    mapping.numeric_fps = { oracle: 'numeric', stable_min: fpsMin ?? PENDING, tolerance: form.tolerance ?? 0.05 }
  }

  // 自定义判据类型：只接受已知类型
  const knownTypes = new Set(METHOD_OPTIONS.map((m) => m.value))
  for (const raw of form.customCriteria) {
    const c = raw.trim()
    if (!c) continue
    if (!knownTypes.has(c)) {
      issues.push({ level: 'warning', message: `未知判据类型「${c}」已丢弃（可选：${Array.from(knownTypes).join('、')}）` })
    }
  }

  const criteria: Record<string, any> = {
    criterion_mapping: mapping,
    oracles,
    ...(Object.keys(hints).length ? { semantic_hints: hints } : {}),
  }

  // ---- defaults ----
  const defaults: Record<string, any> = {}
  if (host) defaults.ssh_host = host
  if (form.timeout) defaults.timeout = form.timeout

  // ---- case_templates ----
  const selectedTemplates = form.templates.length ? form.templates : form.scopes
  const case_templates: Array<Record<string, any>> = []
  for (const scope of SCOPE_OPTIONS) {
    if (!selectedTemplates.includes(scope.category) && !form.scopes.includes(scope.value)) continue
    const params: Record<string, any> = {}
    const focusText = (form.scopeFocus[scope.value] || form.scopeFocus[scope.category] || '').trim()
    if (focusText) params.focus = focusText
    case_templates.push({
      id: 'default',
      category: scope.category,
      name: scope.tplName,
      generator: scope.category,
      params,
      requirement_tags: [],
      version: 1,
    })
  }

  // ---- summary 人话摘要 ----
  const lines: string[] = []
  const boardBits: string[] = []
  if (boardName) boardBits.push(boardName)
  boardBits.push(form.boardType || 'linux')
  if (host) boardBits.push(`SSH ${host}:${form.port ?? 22}`)
  lines.push(`板卡：${boardBits.join(' / ')}${form.user.trim() ? `（用户 ${form.user.trim()}）` : ''}`)

  const passParts: string[] = []
  if (passKw.length) passParts.push(`日志出现 ${passKw.join(' / ')}`)
  if (form.methods.includes('numeric_fps') || form.artifacts.includes('numeric')) {
    passParts.push(form.fpsMin !== null && form.fpsMin !== undefined ? `FPS ≥ ${form.fpsMin}` : 'FPS ≥ <★需实测>')
  }
  if (form.methods.includes('return_code_zero') || form.artifacts.includes('return_code')) passParts.push('返回码 = 0')
  if (form.methods.includes('long_run_no_error')) passParts.push(`持续运行 ≥ ${form.minDuration ?? 0}s 无错误`)
  if (form.methods.includes('loop_no_error')) passParts.push('循环执行无错误')
  lines.push(`通过判定：${passParts.length ? passParts.join(' / ') : '未配置'}`)

  if (failKw.length) lines.push(`失败判定：出现 ${failKw.join('、')}`)

  const artifactBits: string[] = []
  if (form.artifacts.includes('image')) artifactBits.push(`YUV/PNG 图片（至少 ${form.minCount ?? 1} 个）`)
  if (form.artifacts.includes('log')) artifactBits.push('日志文件')
  if (form.artifacts.includes('return_code')) artifactBits.push('返回码 0')
  if (form.artifacts.includes('numeric')) artifactBits.push('FPS / 数值')
  lines.push(`预期产物：${artifactBits.length ? artifactBits.join('、') : '未配置'}`)

  const scopeNames = SCOPE_OPTIONS.filter((s) => selectedTemplates.includes(s.category) || form.scopes.includes(s.value)).map((s) => s.label)
  lines.push(`测试范围：${scopeNames.length ? scopeNames.join('、') : '未选择'}`)
  if (case_templates.length) lines.push(`用例模板：${case_templates.map((t) => t.name).join('、')}`)

  if (pending.length) lines.push(`待实测字段：${pending.join('、')}（保存后可后续补充，不编造物理事实）`)

  return {
    board,
    criteria,
    defaults,
    case_templates,
    pending_fields: Array.from(new Set(pending)),
    issues,
    summary: { lines },
  }
}

/** 从自然语言描述做规则抽取（AI 接口未就绪时的降级草稿）。 */
function draftFromText(text: string, current: WizardForm): Partial<WizardForm> {
  const out: Partial<WizardForm> = {}
  const hostMatch = text.match(/(\d{1,3}(?:\.\d{1,3}){3})/)
  if (hostMatch) out.host = hostMatch[1]
  if (/qnx/i.test(text)) out.boardType = 'qnx'
  else if (/linux/i.test(text)) out.boardType = 'linux'

  const pass: string[] = []
  const fail: string[] = []
  const passMatch = text.match(/(?:通过|成功)[^。；;\n]*/)
  if (passMatch) {
    const seg = passMatch[0]
    for (const kw of ['stream ok', 'fps', 'version', 'init ok', 'success', 'started', 'done']) {
      if (seg.toLowerCase().includes(kw)) pass.push(kw)
    }
  }
  const failMatch = text.match(/(?:失败|异常)[^。；;\n]*/)
  if (failMatch) {
    const seg = failMatch[0]
    for (const kw of FAIL_KEYWORD_PRESETS) {
      if (seg.toLowerCase().includes(kw)) fail.push(kw)
    }
  }
  const fpsMatch = text.match(/(?:fps|帧率)[^\d]{0,8}(\d+(?:\.\d+)?)/i)
  if (fpsMatch) {
    out.fpsMin = Number(fpsMatch[1])
    out.methods = Array.from(new Set([...(current.methods || []), 'numeric_fps']))
    out.artifacts = Array.from(new Set([...(current.artifacts || []), 'numeric']))
  }
  if (pass.length) {
    out.passKeywords = pass
    out.methods = Array.from(new Set([...(out.methods ?? current.methods), 'log_keyword_present']))
  }
  if (fail.length) {
    out.failKeywords = fail
    out.methods = Array.from(new Set([...(out.methods ?? current.methods), 'log_keyword_absent']))
  }
  if (/yuv|png|图片|图像/i.test(text)) {
    out.artifacts = Array.from(new Set([...(out.artifacts ?? current.artifacts), 'image']))
  }
  if (/返回码/.test(text)) {
    out.artifacts = Array.from(new Set([...(out.artifacts ?? current.artifacts), 'return_code']))
  }
  const scopes: string[] = []
  if (/功能/.test(text)) scopes.push('functional')
  if (/性能/.test(text)) scopes.push('performance')
  if (/异常|故障注入/.test(text)) scopes.push('exception')
  if (/长稳/.test(text)) scopes.push('stability')
  if (/启动|起流/.test(text)) scopes.push('boot')
  if (scopes.length) {
    out.scopes = scopes
    out.templates = scopes
  }
  return out
}

type Opt = { value: string; label: string }

function normalizeOptions(
  raw: Array<string | { value: string; label?: string }> | undefined,
  fallback: Opt[],
): Opt[] {
  if (!Array.isArray(raw) || !raw.length) return fallback
  return raw.map((item) => {
    if (typeof item === 'string') {
      const hit = fallback.find((f) => f.value === item)
      return { value: item, label: hit?.label || item }
    }
    const hit = fallback.find((f) => f.value === item.value)
    return { value: item.value, label: item.label || hit?.label || item.value }
  })
}

/** 表单 → 后端 PlatformWizardInput（方案 §4.1） */
export function buildWizardInput(form: WizardForm) {
  return {
    name: form.name.trim(),
    description: form.description.trim(),
    board: {
      name: form.boardName.trim(),
      board_type: form.boardType,
      connection: { type: form.connectionType, host: form.host.trim(), port: form.port ?? 22 },
      user: form.user.trim(),
      workdir: form.workdir.trim(),
      password: form.password,
      components: {
        deserializer: form.deserializer.trim(),
        serializer: form.serializer.trim(),
        power: form.power.trim(),
        sensors_available: form.sensors.filter((v) => v.trim()),
      },
    },
    scope: { categories: form.scopes, focus: form.scopeFocus },
    keywords: { pass: form.passKeywords, fail: form.failKeywords },
    criteria_methods: form.methods,
    artifacts: {
      types: form.artifacts,
      dir: form.artifactDir.trim(),
      pattern: form.filePattern.trim(),
      min_count: form.minCount,
      timeout: form.timeout,
      min_duration: form.minDuration,
      fps_min: form.fpsMin,
      tolerance: form.tolerance,
    },
    advanced: {
      keyword_threshold: form.keywordThreshold,
      custom_criteria: form.customCriteria,
    },
  }
}

function Tip({ text }: { text: string }) {
  return (
    <Tooltip title={text}>
      <QuestionCircleOutlined style={{ color: '#999', marginLeft: 4, cursor: 'help' }} />
    </Tooltip>
  )
}

function pretty(value: unknown) {
  try {
    return JSON.stringify(value ?? {}, null, 2)
  } catch {
    return '{}'
  }
}

interface Props {
  editing: PlatformTemplate | null
  prefillFrom?: PlatformTemplate | null
  saving: boolean
  serverError: string
  onCancel: () => void
  onSave: (payload: WizardSavePayload) => void
}

export default function PlatformWizard({ editing, prefillFrom, saving, serverError, onCancel, onSave }: Props) {
  const initialForm = useMemo(() => {
    if (editing) return formFromPlatform(editing)
    if (prefillFrom) return formFromPlatform(prefillFrom)
    return emptyForm()
  }, [editing, prefillFrom])
  const [form, setForm] = useState<WizardForm>(initialForm)
  const [step, setStep] = useState(0)
  const [stepError, setStepError] = useState('')
  const [generated, setGenerated] = useState<GeneratedPlatform | null>(null)
  const [generating, setGenerating] = useState(false)
  const [jsonEdit, setJsonEdit] = useState(false)
  const [boardText, setBoardText] = useState('{}')
  const [criteriaText, setCriteriaText] = useState('{}')
  const [defaultsText, setDefaultsText] = useState('{}')
  const [templatesText, setTemplatesText] = useState('[]')
  const [draftOpen, setDraftOpen] = useState(false)
  const [draftText, setDraftText] = useState('')
  const [drafting, setDrafting] = useState(false)
  const formRef = useRef(form)
  formRef.current = form
  const [schema, setSchema] = useState<PlatformSchemaResponse | null>(null)
  const [genSource, setGenSource] = useState<'api' | 'local' | null>(null)

  useEffect(() => {
    let alive = true
    getPlatformSchema()
      .then((res) => { if (alive) setSchema(res.data) })
      .catch(() => { /* 后端 schema 接口未就绪时使用内置默认选项 */ })
    return () => { alive = false }
  }, [])

  const boardTypeOptions = useMemo(
    () => normalizeOptions(schema?.board_types, [{ value: 'linux', label: 'linux' }, { value: 'qnx', label: 'qnx' }]),
    [schema],
  )
  const methodOptions = useMemo(
    () => normalizeOptions(schema?.criteria_methods, METHOD_OPTIONS.map((m) => ({ value: m.value, label: m.label })))
      .map((o) => ({ ...o, hint: METHOD_OPTIONS.find((m) => m.value === o.value)?.hint || '' })),
    [schema],
  )
  const artifactOptions = useMemo(
    () => normalizeOptions(schema?.artifact_types, ARTIFACT_OPTIONS.map((a) => ({ value: a.value, label: a.label })))
      .map((o) => ({ ...o, hint: ARTIFACT_OPTIONS.find((a) => a.value === o.value)?.hint || '' })),
    [schema],
  )
  const categoryOptions = useMemo(() => {
    const raw = normalizeOptions(schema?.case_categories, SCOPE_OPTIONS.map((o) => ({ value: o.category, label: o.tplName })))
    return raw.map((o) => {
      const hit = SCOPE_OPTIONS.find((s) => s.category === o.value)
      return { value: o.value, label: hit?.tplName || o.label }
    })
  }, [schema])

  const patch = (p: Partial<WizardForm>) => {
    setStepError('')
    setForm((prev) => ({ ...prev, ...p }))
  }

  const toggleList = (key: 'scopes' | 'templates' | 'methods' | 'artifacts', value: string, checked: boolean) => {
    setStepError('')
    setForm((prev) => {
      const cur = prev[key]
      const next = checked ? Array.from(new Set([...cur, value])) : cur.filter((v) => v !== value)
      const patchObj: Partial<WizardForm> = { [key]: next } as Partial<WizardForm>
      if (key === 'scopes') {
        // 勾选范围时同步勾选同名用例模板
        patchObj.templates = checked
          ? Array.from(new Set([...prev.templates, value]))
          : prev.templates.filter((v) => v !== value)
      }
      return { ...prev, ...patchObj }
    })
  }

  const goNext = () => {
    if (step === 0) {
      if (!NAME_RE.test(form.name.trim())) {
        setStepError('平台名称只能包含字母、数字、下划线和连字符，且以字母或数字开头')
        return
      }
    }
    if (step < 3) {
      setStepError('')
      setStep(step + 1)
    } else {
      // 第 4 步 → 第 5 步：生成预览
      setStep(4)
      setGenerated(null)
      setJsonEdit(false)
    }
  }

  const goPrev = () => {
    setStepError('')
    if (step === 4) setJsonEdit(false)
    setStep(Math.max(0, step - 1))
  }

  const applyGenerated = (gen: GeneratedPlatform) => {
    setGenerated(gen)
    setBoardText(pretty(gen.board))
    setCriteriaText(pretty(gen.criteria))
    setDefaultsText(pretty(gen.defaults))
    setTemplatesText(pretty(gen.case_templates))
  }

  const handleGenerate = async () => {
    setGenerating(true)
    setStepError('')
    const local = buildPlatform(formRef.current)
    try {
      const res = await generatePlatform(buildWizardInput(formRef.current))
      const data = res.data
      const platform = data.platform || {}
      const gen: GeneratedPlatform = {
        board: platform.board || local.board,
        criteria: platform.criteria || local.criteria,
        defaults: platform.defaults || local.defaults,
        case_templates: platform.case_templates || local.case_templates,
        pending_fields: data.pending_fields || local.pending_fields,
        issues: (data.issues || []).map((it) => ({
          level: it.level || 'info',
          message: it.message || it.code || '',
        })).filter((it) => it.message),
        summary: data.summary?.lines?.length ? data.summary : local.summary,
      }
      setGenSource('api')
      applyGenerated(gen)
    } catch {
      // 后端 /api/platforms/generate 尚未就绪或失败：退化为本地规则生成，不阻塞预览
      setGenSource('local')
      applyGenerated(local)
    } finally {
      setGenerating(false)
    }
  }

  const handleSave = () => {
    if (!NAME_RE.test(form.name.trim())) {
      setStepError('平台名称只能包含字母、数字、下划线和连字符，且以字母或数字开头')
      setStep(0)
      return
    }
    let board: Record<string, any>
    let criteria: Record<string, any>
    let defaults: Record<string, any>
    let templates: Array<Record<string, any>>
    try {
      if (jsonEdit) {
        board = JSON.parse(boardText || '{}')
        criteria = JSON.parse(criteriaText || '{}')
        defaults = JSON.parse(defaultsText || '{}')
        const parsed = JSON.parse(templatesText || '[]')
        if (!Array.isArray(parsed)) throw new Error('用例模板必须是数组')
        templates = parsed
      } else {
        const gen = generated ?? buildPlatform(form)
        board = gen.board
        criteria = gen.criteria
        defaults = gen.defaults
        templates = gen.case_templates
      }
    } catch (e) {
      setStepError(`JSON 格式有误：${(e as Error).message}`)
      return
    }
    onSave({
      name: form.name.trim(),
      description: form.description.trim(),
      board,
      criteria,
      defaults,
      case_templates: templates,
    })
  }

  const handleDraft = async () => {
    if (!draftText.trim()) {
      message.warning('请先输入一段平台描述')
      return
    }
    setDrafting(true)
    try {
      const res = await generatePlatformDraft({
        description: draftText.trim(),
        name: formRef.current.name.trim() || undefined,
      })
      const platform = res.data.platform || {}
      const pseudo: PlatformTemplate = {
        name: formRef.current.name,
        description: formRef.current.description,
        updated_at: '',
        board_name: '',
        case_template_count: 0,
        case_categories: [],
        pending_fields: res.data.pending_fields || [],
        board: platform.board || {},
        criteria: platform.criteria || {},
        defaults: platform.defaults || {},
        case_templates: platform.case_templates || [],
      }
      const filled = formFromPlatform(pseudo)
      setForm((prev) => ({
        ...prev,
        ...filled,
        name: prev.name,
        description: prev.description || filled.description,
      }))
      if (res.data.ai_error) {
        message.warning(`AI 不可用，已使用规则骨架草稿：${res.data.ai_error}`)
      } else {
        message.success('已生成草稿并回填表单，请检查各步内容')
      }
    } catch {
      // 接口未就绪：退化为本地规则抽取
      const patchObj = draftFromText(draftText, formRef.current)
      setForm((prev) => ({ ...prev, ...patchObj }))
      message.info('AI 接口暂不可用，已按规则提取草稿并回填，请检查各步内容')
    } finally {
      setDrafting(false)
      setDraftOpen(false)
    }
  }

  const steps = [
    { title: <span>基本信息<Tip text="平台名称、板卡类型与 SSH 连接信息；未填的物理字段会标 <★需实测>" /></span> },
    { title: <span>测试范围<Tip text="勾选要覆盖的测试类型，生成对应的用例模板；关注点写入模板 params" /></span> },
    { title: <span>关键字与判定<Tip text="通过/失败关键字生成 keyword / absent oracle；只生成勾选的判定方式" /></span> },
    { title: <span>预期产物<Tip text="YUV/PNG 图片、日志、返回码、FPS 等产物与阈值，生成 file/return_code/numeric oracle" /></span> },
    { title: <span>生成预览<Tip text="查看人话摘要与生成的 board/criteria/用例模板，确认后保存" /></span> },
  ]

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <Steps current={step} size="small" items={steps} style={{ flex: 1, marginRight: 16 }} />
        <Tooltip title="不想逐项填？输入一段自然语言，工具帮你回填表单（AI 不可用时按规则提取）">
          <Button icon={<RobotOutlined />} onClick={() => setDraftOpen(true)}>用文字描述生成</Button>
        </Tooltip>
      </div>

      {serverError ? <Alert type="error" showIcon message={serverError} style={{ marginBottom: 12 }} /> : null}
      {stepError ? <Alert type="error" showIcon message={stepError} style={{ marginBottom: 12 }} /> : null}
      {editing?.pending_fields?.length ? (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="当前模板仍有字段待实测"
          description={editing.pending_fields.join('、')}
        />
      ) : null}

      {draftOpen ? (
        <Card size="small" style={{ marginBottom: 12, background: '#fafafa' }}>
          <Text strong>用文字描述生成草稿</Text>
          <Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 8 }}>
            例如：“海康板子，linux，ssh 到 192.168.1.10，功能测试为主，日志出现 stream ok 或 fps 大于 25 算通过，出现 error 或 timeout 算失败，预期产生 YUV 图”
          </Paragraph>
          <TextArea
            rows={3}
            value={draftText}
            onChange={(e) => setDraftText(e.target.value)}
            placeholder="描述板卡、连接、测试范围、通过/失败关键字、预期产物…"
          />
          <Space style={{ marginTop: 8 }}>
            <Button type="primary" loading={drafting} onClick={handleDraft}>生成并回填</Button>
            <Button onClick={() => setDraftOpen(false)}>取消</Button>
          </Space>
        </Card>
      ) : null}

      {/* ---------------- 第 1 步：基本信息 ---------------- */}
      {step === 0 ? (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>平台名称 <Text type="danger">*</Text><Tip text="字母/数字开头，仅含字母、数字、下划线、连字符，最长 64 位；作为模板目录名" /></Text>
              <Input
                style={{ width: 260, marginTop: 4 }}
                value={form.name}
                disabled={!!editing}
                onChange={(e) => patch({ name: e.target.value })}
                placeholder="如 hirain_bowneo"
              />
            </div>
            <div style={{ flex: 1, minWidth: 260 }}>
              <Text strong>描述</Text>
              <Input
                style={{ marginTop: 4 }}
                value={form.description}
                onChange={(e) => patch({ description: e.target.value })}
                placeholder="平台说明（可选）"
              />
            </div>
          </div>

          <Divider style={{ margin: '4px 0' }} orientation="left" plain>板卡信息</Divider>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>板卡名称<Tip text="board.name，展示用板卡名称；留空标 <★需实测>" /></Text>
              <Input
                style={{ width: 220, marginTop: 4 }}
                value={form.boardName}
                onChange={(e) => patch({ boardName: e.target.value })}
                placeholder="如 海康_BW100"
              />
            </div>
            <div>
              <Text strong>板卡类型</Text>
              <Select
                style={{ width: 140, marginTop: 4 }}
                value={form.boardType}
                onChange={(v) => patch({ boardType: v })}
                options={boardTypeOptions}
              />
            </div>
            <div>
              <Text strong>连接方式</Text>
              <Select
                style={{ width: 140, marginTop: 4 }}
                value={form.connectionType}
                onChange={(v) => patch({ connectionType: v })}
                options={[
                  { value: 'ssh', label: 'SSH' },
                  { value: 'serial', label: '串口' },
                  { value: 'adb', label: 'ADB' },
                  { value: 'local', label: '本地' },
                ]}
              />
            </div>
          </div>

          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>SSH host<Tip text="写入 board.connection.host，同时预填 defaults.ssh_host；留空标 <★需实测>" /></Text>
              <Input
                style={{ width: 220, marginTop: 4 }}
                value={form.host}
                onChange={(e) => patch({ host: e.target.value })}
                placeholder="如 192.168.1.10（留空标待实测）"
              />
            </div>
            <div>
              <Text strong>端口</Text>
              <InputNumber
                style={{ width: 100, marginTop: 4 }}
                min={1}
                max={65535}
                value={form.port}
                onChange={(v) => patch({ port: v })}
              />
            </div>
            <div>
              <Text strong>用户名</Text>
              <Input
                style={{ width: 160, marginTop: 4 }}
                value={form.user}
                onChange={(e) => patch({ user: e.target.value })}
                placeholder="如 root"
              />
            </div>
            <div>
              <Text strong>工作目录<Tip text="板端程序/产物所在目录，写入 board.workdir；留空标 <★需实测>" /></Text>
              <Input
                style={{ width: 220, marginTop: 4 }}
                value={form.workdir}
                onChange={(e) => patch({ workdir: e.target.value })}
                placeholder="如 /home/root/app"
              />
            </div>
            <div>
              <Text strong>密码<Tip text="可选；留空时回落全局 SSH 配置" /></Text>
              <Input.Password
                style={{ width: 180, marginTop: 4 }}
                value={form.password}
                onChange={(e) => patch({ password: e.target.value })}
                placeholder="可选，留空回落全局 SSH 配置"
              />
            </div>
          </div>

          <Divider style={{ margin: '4px 0' }} orientation="left" plain>硬件组件（可选）</Divider>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>解串器</Text>
              <Input style={{ width: 170, marginTop: 4 }} value={form.deserializer} onChange={(e) => patch({ deserializer: e.target.value })} placeholder="如 MAX96712" />
            </div>
            <div>
              <Text strong>加串器</Text>
              <Input style={{ width: 170, marginTop: 4 }} value={form.serializer} onChange={(e) => patch({ serializer: e.target.value })} placeholder="如 MAX96717" />
            </div>
            <div>
              <Text strong>电源</Text>
              <Input style={{ width: 170, marginTop: 4 }} value={form.power} onChange={(e) => patch({ power: e.target.value })} placeholder="如 PMIC / 12V" />
            </div>
            <div style={{ minWidth: 260, flex: 1 }}>
              <Text strong>可用 Sensor</Text>
              <Select
                mode="tags"
                style={{ width: '100%', marginTop: 4 }}
                value={form.sensors}
                onChange={(v) => patch({ sensors: v })}
                placeholder="输入后回车添加，如 IMX390（留空标待实测）"
                tokenSeparators={[',', '，']}
              />
            </div>
          </div>
          <Alert
            type="info"
            showIcon
            style={{ marginTop: 4 }}
            message={`mask 位、sensor 实测等物理事实不会自动编造，生成时会标记为 ${PENDING} 并在预览中提醒`}
          />
        </Space>
      ) : null}

      {/* ---------------- 第 2 步：测试范围 ---------------- */}
      {step === 1 ? (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Text strong>选择要覆盖的测试范围（勾选后自动生成对应用例模板）</Text>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {SCOPE_OPTIONS.map((opt) => {
              const checked = form.scopes.includes(opt.value)
              return (
                <Card key={opt.value} size="small" bodyStyle={{ padding: '8px 12px' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                    <Checkbox
                      checked={checked}
                      onChange={(e) => toggleList('scopes', opt.value, e.target.checked)}
                    >
                      <Text strong>{opt.label}</Text>
                    </Checkbox>
                    <Input
                      style={{ flex: 1 }}
                      disabled={!checked}
                      value={form.scopeFocus[opt.value] || ''}
                      onChange={(e) => patch({ scopeFocus: { ...form.scopeFocus, [opt.value]: e.target.value } })}
                      placeholder={`关注点（可选）：${opt.focusHint}`}
                    />
                  </div>
                </Card>
              )
            })}
          </div>
          <div>
            <Text strong>用例分类模板</Text>
            <Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 6 }}>
              保存时会为每个勾选的分类生成一个标准用例模板（id: default）
            </Paragraph>
            <Space wrap>
              {categoryOptions.map((opt) => (
                <Checkbox
                  key={opt.value}
                  checked={form.templates.includes(opt.value)}
                  onChange={(e) => toggleList('templates', opt.value, e.target.checked)}
                >
                  {opt.label}
                </Checkbox>
              ))}
            </Space>
          </div>
          <div>
            <Text strong>说明</Text>
            <TextArea
              rows={2}
              style={{ marginTop: 4 }}
              value={form.description}
              onChange={(e) => patch({ description: e.target.value })}
              placeholder="补充说明（可选）"
            />
          </div>
        </Space>
      ) : null}

      {/* ---------------- 第 3 步：关键字与判定 ---------------- */}
      {step === 2 ? (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div>
            <Text strong>通过关键字（回车添加标签）<Tip text="生成 oracles.keyword 与 criterion_mapping.log_keyword_present" /></Text>
            <Select
              mode="tags"
              style={{ width: '100%', marginTop: 4 }}
              value={form.passKeywords}
              onChange={(v) => patch({ passKeywords: v })}
              placeholder="例如：stream ok、fps、version"
              tokenSeparators={[',', '，']}
            />
            <div style={{ marginTop: 6 }}>
              <Text type="secondary" style={{ fontSize: 12, marginRight: 6 }}>常见：</Text>
              <Space size={4} wrap>
                {PASS_KEYWORD_PRESETS.map((kw) => (
                  <Tag
                    key={kw}
                    style={{ cursor: 'pointer' }}
                    color={form.passKeywords.includes(kw) ? 'green' : undefined}
                    onClick={() => {
                      if (!form.passKeywords.includes(kw)) patch({ passKeywords: [...form.passKeywords, kw] })
                    }}
                  >
                    + {kw}
                  </Tag>
                ))}
              </Space>
            </div>
          </div>

          <div>
            <Text strong>失败关键字（回车添加标签）<Tip text="生成 oracles.absent 与 criterion_mapping.log_keyword_absent，并写入 semantic_hints" /></Text>
            <Select
              mode="tags"
              style={{ width: '100%', marginTop: 4 }}
              value={form.failKeywords}
              onChange={(v) => patch({ failKeywords: v })}
              placeholder="例如：error、timeout、fail"
              tokenSeparators={[',', '，']}
            />
            <div style={{ marginTop: 6 }}>
              <Text type="secondary" style={{ fontSize: 12, marginRight: 6 }}>常见：</Text>
              <Space size={4} wrap>
                {FAIL_KEYWORD_PRESETS.map((kw) => (
                  <Tag
                    key={kw}
                    style={{ cursor: 'pointer' }}
                    color={form.failKeywords.includes(kw) ? 'red' : undefined}
                    onClick={() => {
                      if (!form.failKeywords.includes(kw)) patch({ failKeywords: [...form.failKeywords, kw] })
                    }}
                  >
                    + {kw}
                  </Tag>
                ))}
              </Space>
            </div>
          </div>

          <div>
            <Text strong>判定方式（只生成勾选的判据）<Tip text="未勾选的 oracle 不会写入 criteria，避免“写了但执行器不用”" /></Text>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
              {methodOptions.map((m) => (
                <Checkbox
                  key={m.value}
                  checked={form.methods.includes(m.value)}
                  onChange={(e) => toggleList('methods', m.value, e.target.checked)}
                >
                  {m.label}
                  <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>{m.hint}</Text>
                </Checkbox>
              ))}
            </div>
          </div>

          <Collapse
            size="small"
            items={[
              {
                key: 'adv',
                label: '高级选项（关键字阈值 / 自定义判据类型）',
                children: (
                  <Space direction="vertical" size={10} style={{ width: '100%' }}>
                    <div>
                      <Text strong>关键字阈值</Text>
                      <InputNumber
                        style={{ width: 140, marginLeft: 12 }}
                        min={0}
                        max={1}
                        step={0.05}
                        value={form.keywordThreshold}
                        onChange={(v) => patch({ keywordThreshold: v })}
                      />
                      <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>0~1，默认 0.8</Text>
                    </div>
                    <div>
                      <Text strong>自定义判据类型</Text>
                      <Select
                        mode="tags"
                        style={{ width: '100%', marginTop: 4 }}
                        value={form.customCriteria}
                        onChange={(v) => patch({ customCriteria: v })}
                        placeholder="仅允许已知判据类型，未知类型会被丢弃并提示"
                      />
                    </div>
                  </Space>
                ),
              },
            ]}
          />
        </Space>
      ) : null}

      {/* ---------------- 第 4 步：预期产物 ---------------- */}
      {step === 3 ? (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div>
            <Text strong>产物类型<Tip text="生成 oracles.file / return_code / numeric 与对应 criterion_mapping" /></Text>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
              {artifactOptions.map((a) => (
                <Checkbox
                  key={a.value}
                  checked={form.artifacts.includes(a.value)}
                  onChange={(e) => toggleList('artifacts', a.value, e.target.checked)}
                >
                  {a.label}
                  <Text type="secondary" style={{ fontSize: 12, marginLeft: 8 }}>{a.hint}</Text>
                </Checkbox>
              ))}
            </div>
          </div>

          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>产物目录</Text>
              <Input
                style={{ width: 260, marginTop: 4 }}
                value={form.artifactDir}
                onChange={(e) => patch({ artifactDir: e.target.value })}
                placeholder="如 /home/root/output（留空标待实测）"
              />
            </div>
            <div>
              <Text strong>文件名模式</Text>
              <Input
                style={{ width: 200, marginTop: 4 }}
                value={form.filePattern}
                onChange={(e) => patch({ filePattern: e.target.value })}
                placeholder="如 *.yuv"
              />
            </div>
            <div>
              <Text strong>最小数量</Text>
              <InputNumber
                style={{ width: 110, marginTop: 4 }}
                min={0}
                value={form.minCount}
                onChange={(v) => patch({ minCount: v })}
              />
            </div>
          </div>

          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>用例超时（秒）</Text>
              <InputNumber
                style={{ width: 140, marginTop: 4 }}
                min={0}
                value={form.timeout}
                onChange={(v) => patch({ timeout: v })}
              />
            </div>
            <div>
              <Text strong>最短时长（秒）</Text>
              <InputNumber
                style={{ width: 140, marginTop: 4 }}
                min={0}
                value={form.minDuration}
                onChange={(v) => patch({ minDuration: v })}
              />
            </div>
          </div>

          <Divider style={{ margin: '4px 0' }} orientation="left" plain>数值判定（FPS 等）</Divider>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <div>
              <Text strong>最小值（如 fps ≥）<Tip text="写入 oracles.numeric.stable_min；留空标 <★需实测>" /></Text>
              <InputNumber
                style={{ width: 160, marginTop: 4 }}
                min={0}
                value={form.fpsMin}
                onChange={(v) => patch({ fpsMin: v })}
                placeholder="留空标待实测"
              />
            </div>
            <div>
              <Text strong>容差</Text>
              <InputNumber
                style={{ width: 140, marginTop: 4 }}
                min={0}
                max={1}
                step={0.01}
                value={form.tolerance}
                onChange={(v) => patch({ tolerance: v })}
              />
            </div>
          </div>
        </Space>
      ) : null}

      {/* ---------------- 第 5 步：生成预览 ---------------- */}
      {step === 4 ? (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={generating}
              onClick={handleGenerate}
            >
              {generated ? '重新生成配置' : '生成配置'}
            </Button>
            {generated ? (
              <Text type="success">
                <CheckCircleOutlined style={{ marginRight: 4 }} />
                已生成，确认无误后保存
              </Text>
            ) : (
              <Text type="secondary">点击「生成配置」查看人话摘要与生成的 board / criteria / 用例模板</Text>
            )}
          </div>

          {generated ? (
            <>
              <Card
                size="small"
                title="配置摘要（人话）"
                extra={
                  <Space size={8}>
                    {genSource === 'local' ? <Tag color="orange">本地规则预览（生成接口未就绪）</Tag> : null}
                    <Button size="small" onClick={goPrev}>返回修改</Button>
                  </Space>
                }
              >
                <Space direction="vertical" size={4} style={{ width: '100%' }}>
                  {generated.summary.lines.map((line, idx) => (
                    <Text key={idx}>• {line}</Text>
                  ))}
                </Space>
              </Card>

              {generated.pending_fields.length ? (
                <Alert
                  type="warning"
                  showIcon
                  message="以下字段仍需实测确认（已用占位符标记，不阻塞保存）"
                  description={generated.pending_fields.join('、')}
                />
              ) : null}

              {generated.issues.length ? (
                <Alert
                  type="info"
                  showIcon
                  message="生成提示"
                  description={
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {generated.issues.map((it, idx) => <li key={idx}>{it.message}</li>)}
                    </ul>
                  }
                />
              ) : null}

              <Card
                size="small"
                title="生成的配置"
                extra={
                  <Space size={8}>
                    <Text type="secondary" style={{ fontSize: 12 }}>编辑 JSON</Text>
                    <Switch
                      size="small"
                      checked={jsonEdit}
                      onChange={(v) => {
                        if (v) {
                          // 进入编辑模式时以最新生成结果为准
                          setBoardText(pretty(generated.board))
                          setCriteriaText(pretty(generated.criteria))
                          setDefaultsText(pretty(generated.defaults))
                          setTemplatesText(pretty(generated.case_templates))
                        }
                        setJsonEdit(v)
                      }}
                    />
                  </Space>
                }
              >
                <Tabs
                  size="small"
                  items={[
                    {
                      key: 'board',
                      label: 'board',
                      children: jsonEdit
                        ? <TextArea rows={10} value={boardText} onChange={(e) => setBoardText(e.target.value)} style={{ fontFamily: 'monospace' }} />
                        : <pre style={{ margin: 0, maxHeight: 260, overflow: 'auto', fontSize: 12 }}>{pretty(generated.board)}</pre>,
                    },
                    {
                      key: 'criteria',
                      label: 'criteria',
                      children: jsonEdit
                        ? <TextArea rows={10} value={criteriaText} onChange={(e) => setCriteriaText(e.target.value)} style={{ fontFamily: 'monospace' }} />
                        : <pre style={{ margin: 0, maxHeight: 260, overflow: 'auto', fontSize: 12 }}>{pretty(generated.criteria)}</pre>,
                    },
                    {
                      key: 'templates',
                      label: `用例模板 (${generated.case_templates.length})`,
                      children: jsonEdit
                        ? <TextArea rows={10} value={templatesText} onChange={(e) => setTemplatesText(e.target.value)} style={{ fontFamily: 'monospace' }} />
                        : <pre style={{ margin: 0, maxHeight: 260, overflow: 'auto', fontSize: 12 }}>{pretty(generated.case_templates)}</pre>,
                    },
                    {
                      key: 'defaults',
                      label: 'defaults',
                      children: jsonEdit
                        ? <TextArea rows={8} value={defaultsText} onChange={(e) => setDefaultsText(e.target.value)} style={{ fontFamily: 'monospace' }} />
                        : <pre style={{ margin: 0, maxHeight: 260, overflow: 'auto', fontSize: 12 }}>{pretty(generated.defaults)}</pre>,
                    },
                  ]}
                />
              </Card>
            </>
          ) : (
            <Card size="small" style={{ background: '#fafafa' }}>
              <Space direction="vertical" size={4}>
                <Text type="secondary"><EyeOutlined style={{ marginRight: 6 }} />生成后这里会显示：</Text>
                <Text>• 人话摘要（通过/失败判定、预期产物、测试范围）</Text>
                <Text>• 生成的 board / criteria / 用例模板 / defaults</Text>
                <Text>• 待实测字段提醒（不编造物理事实）</Text>
              </Space>
            </Card>
          )}
        </Space>
      ) : null}

      {/* ---------------- 底部按钮 ---------------- */}
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 20, paddingTop: 12, borderTop: '1px solid #f0f0f0' }}>
        <Button onClick={onCancel}>取消</Button>
        <Space>
          {step > 0 ? <Button icon={<ArrowLeftOutlined />} onClick={goPrev}>上一步</Button> : null}
          {step < 4 ? (
            <Button type="primary" onClick={goNext}>下一步</Button>
          ) : (
            <Button
              type="primary"
              loading={saving}
              disabled={!generated}
              onClick={handleSave}
            >
              保存模板
            </Button>
          )}
        </Space>
      </div>
    </div>
  )
}
