/**
 * 软件测试 — 平台配置页（Phase 0，只读）。
 *
 * 平台差异（判据阈值、Oracle 映射、fps 容差、板卡能力）收敛在
 * backend/runtime/profiles/ 的三层 YAML 里：
 *
 *   defaults.yaml         所有项目共享
 *   boards/<name>.yaml    板卡能力，由项目 profile 的 board 字段引用
 *   projects/<name>.yaml  项目差异，只写与 defaults 不同的部分
 *
 * 本页只做三件事：列文件、校验、看合并结果。Phase 0 不提供在线编辑。
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Alert, Button, Card, Collapse, Divider, Empty, Input, InputNumber, Modal, Select, Space, Spin, Switch,
  Table, Tag, Tooltip,
  Typography, Upload, message,
} from 'antd'
import {
  CheckCircleOutlined, CloseCircleOutlined, CopyOutlined, DownloadOutlined, ExperimentOutlined,
  FileAddOutlined, ImportOutlined, ReloadOutlined, SettingOutlined, SlidersOutlined,
  ThunderboltOutlined, WarningOutlined,
} from '@ant-design/icons'
import {
  listProfiles, getProfile, resolveProfile, importBoardProfile, resolveCredentials,
  generateProfileDraft, probeProfileBoard, tuneProfileThresholds,
  listProfileDiffFields, buildProfileDiffDraft, exportProfile, importProjectSkill,
  aiGenerateProfile,
} from '../api/profileApi'
import type {
  BoardCredentials, ProfileAIGenerateResponse, ProfileDiffField,
  ProfileDiffDraftResponse,
  ProfileExportResponse, ProfileGenerateResponse, ProfileIssue, ProfileListResponse,
  ProfileProbeResponse, ProfileResolveResponse, ProfileSkillImportResponse,
  ProfileTuneResponse, ProfileValidation,
} from '../api/profileApi'
import {
  listTestProjects, type TestProjectSummary,
  getProjectCriteria, updateProjectCriteria,
} from '../api/testProjectApi'

const { Title, Paragraph, Text } = Typography

/** 与 backend/app/core/profile_gen.py 的 PENDING_MARK 保持一致 */
const PENDING_MARK = '<★需实测>'

/** 极简 YAML 输出：只用于展示后端已合好的 dict，不做锚点/多行字符串等高级特性 */
function dumpYaml(value: unknown, indent = 0): string {
  const pad = '  '.repeat(indent)
  const scalar = (v: unknown): string => {
    if (v === null || v === undefined) return 'null'
    if (typeof v === 'boolean' || typeof v === 'number') return String(v)
    return JSON.stringify(String(v))
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return `${pad}[]`
    return value
      .map((item) => {
        if (item !== null && typeof item === 'object') {
          return `${pad}-\n${dumpYaml(item, indent + 1)}`
        }
        return `${pad}- ${scalar(item)}`
      })
      .join('\n')
  }
  if (value !== null && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
    if (entries.length === 0) return `${pad}{}`
    return entries
      .map(([k, v]) => {
        if (v !== null && typeof v === 'object') {
          const empty = Array.isArray(v) ? v.length === 0 : Object.keys(v).length === 0
          return empty ? `${pad}${k}: ${Array.isArray(v) ? '[]' : '{}'}` : `${pad}${k}:\n${dumpYaml(v, indent + 1)}`
        }
        return `${pad}${k}: ${scalar(v)}`
      })
      .join('\n')
  }
  return `${pad}${scalar(value)}`
}

const LAYER_LABEL: Record<string, string> = {
  defaults: '默认层',
  projects: '项目层',
  boards: '板卡层',
}

/** 判据类型的口语化名字 */
const CRITERION_LABEL: Record<string, string> = {
  log_keyword_present: '日志关键字匹配判定',
  log_keyword_absent: '日志关键字缺失判定',
  return_code_zero: '命令返回码判定',
  file_exists_yuv: 'YUV 文件产出判定',
  long_run_no_error: '长时间运行无错误判定',
  loop_no_error: '循环运行无错误判定',
  numeric_fps: '帧率数值判定',
}

/** 判定方式（oracle）的口语化说明 */
const ORACLE_LABEL: Record<string, string> = {
  keyword: '匹配日志关键字',
  absent: '检查日志里不出现关键字',
  return_code: '看命令返回码是否为 0',
  file: '看是否产出文件',
  duration: '看能否持续运行到指定时长',
  loop: '看循环若干轮是否都无错误',
  numeric: '比对输出里的数值',
}

/** 阈值 / 容差这类数值在各自判据下的含义与展示方式 */
type ValueHint = {
  label: string
  format: (value: string) => string
  note?: string
}

const VALUE_HINT: Record<string, ValueHint> = {
  'criterion_mapping.log_keyword_present.threshold': {
    label: '通过阈值',
    format: (v) => `${fmtPercent(v)}（日志里的关键字至少有 ${fmtPercent(v)} 对上才算通过）`,
  },
  'criterion_mapping.numeric_fps.tolerance': {
    label: '允许偏差',
    format: (v) => `±${fmtPercent(v)}（实测帧率与预期相差不超过这个比例就算通过）`,
  },
  'criterion_mapping.file_exists_yuv.min_count': {
    label: '最少文件数',
    format: (v) => `${v} 个（至少产出这么多个文件才算通过）`,
  },
  'oracles.duration.min_seconds': {
    label: '最少运行时长',
    format: (v) => `${v} 秒`,
  },
  'oracles.loop.min_rounds': {
    label: '最少循环轮数',
    format: (v) => `${v} 轮`,
  },
  'oracles.fps.tolerance': {
    label: '允许偏差',
    format: (v) => `±${fmtPercent(v)}`,
  },
  'oracles.fps.stable_min': {
    label: '稳定帧率下限',
    format: (v) => `${v} 帧/秒（低于此值视为帧率不稳定）`,
  },
}

/** 0.7 → 70%；非数字原样返回 */
function fmtPercent(value: string): string {
  const num = Number(value)
  if (!Number.isFinite(num)) return value
  return `${parseFloat((num * 100).toFixed(2))}%`
}

/** 把叶子键路径翻译成「中文名 + 一句话说明」，认不出的保留技术路径 */
function describePath(path: string): { label: string; tech: string; note?: string } {
  if (path === 'name') return { label: '配置名称', tech: path }
  if (path === 'inherit') return { label: '继承来源', tech: path, note: '本项目以哪个板卡 profile 打底' }
  if (path === 'semantic_hints') {
    return { label: '语义提示词', tech: path, note: '判据解析时用于理解写法上的变体' }
  }

  // criterion_mapping.<type>.<field>
  const critMatch = path.match(/^criterion_mapping\.([^.[\]]+)\.([^.[\]]+)$/)
  if (critMatch) {
    const [, crit, field] = critMatch
    const critName = CRITERION_LABEL[crit] || crit
    const hint = VALUE_HINT[path]
    if (field === 'oracle') {
      return {
        label: `${critName} — 判定方式`,
        tech: path,
        note: ORACLE_LABEL[crit] || undefined,
      }
    }
    if (field === 'threshold' || field === 'tolerance' || field === 'min_count') {
      return {
        label: `${critName} — ${hint?.label || field}`,
        tech: path,
        note: hint?.note,
      }
    }
    return { label: `${critName} — ${field}`, tech: path }
  }

  // oracles.<oracle>.<field>
  const oracleMatch = path.match(/^oracles\.([^.[\]]+)\.([^.[\]]+)$/)
  if (oracleMatch) {
    const [, oracle, field] = oracleMatch
    const hint = VALUE_HINT[path]
    const oracleName: Record<string, string> = {
      fps: '帧率判据', duration: '时长判据', loop: '循环判据', file: '文件判据',
      keyword: '关键字判据', return_code: '返回码判据',
    }
    return {
      label: `${oracleName[oracle] || oracle} — ${hint?.label || field}`,
      tech: path,
    }
  }

  return { label: path, tech: path }
}

/** 某个叶子键的「给用户看的生效值」 */
function displayValue(path: string, raw: string): string {
  const hint = VALUE_HINT[path]
  if (hint) return hint.format(raw)
  if (path.endsWith('.oracle')) return ORACLE_LABEL[raw] || raw
  return raw
}

/** 来源层 → 用户说法 */
function originLabel(origin: string): string {
  if (!origin) return '—'
  if (origin === 'defaults.yaml') return '全局默认'
  if (origin.startsWith('projects/')) return '本项目覆盖'
  if (origin.startsWith('boards/')) return '板卡覆盖'
  return origin
}

function levelTag(level: ProfileIssue['level']) {
  if (level === 'error') return <Tag color="red">错误</Tag>
  if (level === 'warning') return <Tag color="orange">警告</Tag>
  return <Tag color="blue">提示</Tag>
}

/**
 * 「这些配置影响什么」对照表。
 *
 * 每一行都对着后端真实读取点写，改文案前先确认是不是还有人读：
 * app/core/profile_consumption.py 的 _CONSUMED 是这份说明的唯一事实来源，
 * 有 tests/test_profile_consumption_guard.py 核对它和执行器源码一致。
 */
type CriteriaImpactRow = {
  key: string
  item: string
  consumer: string
  cases: string
  fallback: string
}

const CRITERIA_IMPACT: CriteriaImpactRow[] = [
  {
    key: 'gate',
    item: '判据参与判定（总开关）',
    consumer: '规则前置校验',
    cases: '开：下面 4 项阈值和故障关键字都会参与否决；关：整段不读，判定全部交给 AI',
    fallback: '关闭',
  },
  {
    key: 'threshold',
    item: '关键字匹配率 ≥ N%',
    consumer: '规则判定（ExpectedResultParser）',
    cases: '预期结果要求「日志/输出包含某关键字」的用例（keyword oracle）。唯一不受总开关影响的项',
    fallback: '80%',
  },
  {
    key: 'duration',
    item: '老化至少 N 分钟',
    consumer: '规则前置校验（oracles.duration）',
    cases: '预期结果写了「N 小时 / 老化 / 长时间跑测 / 持续运行 / soak」的用例；开关关闭时不读',
    fallback: '1 分钟（60 秒）',
  },
  {
    key: 'loop',
    item: '循环至少 N 轮',
    consumer: '规则前置校验（oracles.loop）',
    cases: '预期结果写了「反复起流 / 循环 / 重复 N 次 / loop」的用例；开关关闭时不读',
    fallback: '2 轮',
  },
  {
    key: 'file',
    item: '产物至少 N 个',
    consumer: '规则前置校验（oracles.file）',
    cases: '预期结果写了「.yuv/.raw/.png/.jpg 文件」或「生成 N 个文件」的用例；开关关闭时不读',
    fallback: '1 个',
  },
  {
    key: 'fps',
    item: '帧率不低于 N fps',
    consumer: '规则前置校验（oracles.fps）',
    cases: '预期结果写了「N fps」的用例；开关关闭时不读。只比最低帧率，容差暂未接入',
    fallback: '20.0 fps',
  },
  {
    key: 'keywords',
    item: '故障关键字',
    consumer: '规则前置校验（故障扫描）',
    cases: '所有用例都受影响：不看预期结果文本，实际输出里出现任意一个即判 Fail；开关关闭时不读',
    fallback: '不检查',
  },
  {
    key: 'board',
    item: '板卡 IP / 端口 / 密码 / 工作目录',
    consumer: '执行链路（SSH 连接），不是判定',
    cases: '所有需要连板执行的用例。板卡组件不匹配只标 HwMismatch，用例照常执行',
    fallback: '沿用 SSH 连接配置，再回落内置默认',
  },
]

const CRITERIA_IMPACT_COLUMNS = [
  { title: '配置项', dataIndex: 'item', width: 170 },
  { title: '谁在用', dataIndex: 'consumer', width: 190 },
  { title: '影响哪些测试用例', dataIndex: 'cases' },
  { title: '留空时', dataIndex: 'fallback', width: 160 },
]

export default function PlatformConfigPage() {
  const [list, setList] = useState<ProfileListResponse>()
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState('')
  const [content, setContent] = useState('')
  const [validation, setValidation] = useState<ProfileValidation>()
  const [reading, setReading] = useState(false)

  const [projects, setProjects] = useState<TestProjectSummary[]>([])
  const [projectId, setProjectId] = useState('')
  const [preview, setPreview] = useState<ProfileResolveResponse>()
  const [previewLoading, setPreviewLoading] = useState(false)
  const [importing, setImporting] = useState(false)
  const [credentials, setCredentials] = useState<BoardCredentials>()

  // 项目判据：界面表单直接存进 project.json 的 test.criteria（不碰 YAML）
  const [pcLoading, setPcLoading] = useState(false)
  const [pcSaving, setPcSaving] = useState(false)
  const [pcSource, setPcSource] = useState<'inline' | 'file'>('file')
  const [pcGate, setPcGate] = useState(false)
  const [pcThreshold, setPcThreshold] = useState<number | null>(80)
  const [pcDurationMinutes, setPcDurationMinutes] = useState<number | null>(null)
  const [pcLoopRounds, setPcLoopRounds] = useState<number | null>(null)
  const [pcFileMin, setPcFileMin] = useState<number | null>(null)
  const [pcFpsMin, setPcFpsMin] = useState<number | null>(null)
  const [pcFaultKeywords, setPcFaultKeywords] = useState('')
  const [pcBoardHost, setPcBoardHost] = useState('')
  const [pcBoardPort, setPcBoardPort] = useState<number | null>(null)
  const [pcBoardPassword, setPcBoardPassword] = useState('')
  const [pcBoardWorkdir, setPcBoardWorkdir] = useState('')

  /** 高级入口默认收起：YAML 文件编辑只是给批量维护用的，日常走表单。 */
  const [advanced, setAdvanced] = useState(false)

  const [platformPath, setPlatformPath] = useState('')
  const [draftName, setDraftName] = useState('')
  const [boardHost, setBoardHost] = useState('')
  const [streamCmd, setStreamCmd] = useState('')
  const [generating, setGenerating] = useState(false)
  const [probing, setProbing] = useState(false)
  const [generateResult, setGenerateResult] = useState<ProfileGenerateResponse>()
  const [probeResult, setProbeResult] = useState<ProfileProbeResponse>()
  const [tuning, setTuning] = useState(false)
  const [tuneResult, setTuneResult] = useState<ProfileTuneResponse>()

  // 差异表单：只问业务问题，后端翻译成 YAML
  const [diffFields, setDiffFields] = useState<ProfileDiffField[]>([])
  const [diffAnswers, setDiffAnswers] = useState<Record<string, number | string | null>>({})
  const [diffName, setDiffName] = useState('')
  const [diffBuilding, setDiffBuilding] = useState(false)
  const [diffResult, setDiffResult] = useState<ProfileDiffDraftResponse>()

  // 单文件导出
  const [exporting, setExporting] = useState(false)
  const [exportResult, setExportResult] = useState<ProfileExportResponse>()
  const [exportOpen, setExportOpen] = useState(false)

  // 项目 skill 包导入
  const [skillPath, setSkillPath] = useState('')
  const [skillImporting, setSkillImporting] = useState(false)
  const [skillResult, setSkillResult] = useState<ProfileSkillImportResponse>()

  // AI 起草配置
  const [aiDescription, setAiDescription] = useState('')
  const [aiDraftName, setAiDraftName] = useState('')
  const [aiHost, setAiHost] = useState('')
  const [aiGenerating, setAiGenerating] = useState(false)
  const [aiResult, setAiResult] = useState<ProfileAIGenerateResponse>()

  const fileOptions = useMemo(() => {
    const opts: Array<{ value: string; label: string }> = []
    if (list?.defaults) opts.push({ value: list.defaults, label: 'defaults.yaml（默认层）' })
    for (const p of list?.projects || []) opts.push({ value: p, label: `${p}（项目层）` })
    for (const b of list?.boards || []) opts.push({ value: b, label: `${b}（板卡层）` })
    return opts
  }, [list])

  const loadList = useCallback(async () => {
    setLoading(true)
    try {
      const res = (await listProfiles()).data
      setList(res)
      setSelected((cur) => cur || res.projects[0] || res.defaults || '')
    } catch {
      message.error('读取平台配置目录失败')
    } finally {
      setLoading(false)
    }
  }, [])

  const loadFile = useCallback(async (path: string) => {
    if (!path) return
    setReading(true)
    try {
      const res = (await getProfile(path)).data
      setContent(res.content)
      setValidation(res.validation)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '读取 profile 失败')
      setContent('')
      setValidation(undefined)
    } finally {
      setReading(false)
    }
  }, [])

  const loadPreview = useCallback(async (pid: string) => {
    setPreviewLoading(true)
    try {
      setPreview((await resolveProfile(pid)).data)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '合并预览失败')
      setPreview(undefined)
    } finally {
      setPreviewLoading(false)
    }
  }, [])

  /** 读项目内联判据，把生效值填回表单（界面看到的就是真正起作用的值） */
  const loadProjectCriteria = useCallback(async (pid: string) => {
    if (!pid) {
      setPcSource('file')
      return
    }
    setPcLoading(true)
    try {
      const body = (await getProjectCriteria(pid)).data
      setPcSource(body.source)
      const merged = body.resolved || {}
      const mapping = merged.criterion_mapping || {}
      const oracles = merged.oracles || {}

      setPcGate(body.gate_mode === 'on')
      const threshold = mapping.log_keyword_present?.threshold
      setPcThreshold(typeof threshold === 'number' ? Math.round(threshold * 100) : null)

      const minSeconds = oracles.duration?.min_seconds
      setPcDurationMinutes(
        typeof minSeconds === 'number' && minSeconds > 0
          ? Math.round((minSeconds / 6)) / 10
          : null,
      )
      setPcLoopRounds(typeof oracles.loop?.min_rounds === 'number' ? oracles.loop.min_rounds : null)
      setPcFileMin(typeof oracles.file?.min_count === 'number' ? oracles.file.min_count : null)
      setPcFpsMin(typeof oracles.fps?.stable_min === 'number' ? oracles.fps.stable_min : null)

      const keywords = merged.fault_keywords
      setPcFaultKeywords(
        Array.isArray(keywords) ? keywords.join('\n') : typeof keywords === 'string' ? keywords : '',
      )

      const board = merged.board || {}
      setPcBoardHost(typeof board.host === 'string' ? board.host : '')
      setPcBoardPort(typeof board.port === 'number' ? board.port : null)
      setPcBoardPassword(typeof board.password === 'string' ? board.password : '')
      setPcBoardWorkdir(typeof board.workdir === 'string' ? board.workdir : '')
    } catch {
      setPcSource('file')
    } finally {
      setPcLoading(false)
    }
  }, [])

  /** 表单 → criteria 对象：只写填了的项，留空的不写（留空即用 defaults） */
  const buildProjectCriteria = (): Record<string, any> => {
    const criteria: Record<string, any> = { oracle_gate: pcGate ? 'on' : 'off' }

    if (pcThreshold != null) {
      criteria.criterion_mapping = {
        log_keyword_present: { oracle: 'keyword', threshold: pcThreshold / 100 },
      }
    }

    const oracles: Record<string, any> = {}
    if (pcDurationMinutes != null && pcDurationMinutes > 0) {
      oracles.duration = { min_seconds: Math.round(pcDurationMinutes * 60) }
    }
    if (pcLoopRounds != null && pcLoopRounds > 0) oracles.loop = { min_rounds: pcLoopRounds }
    if (pcFileMin != null && pcFileMin > 0) oracles.file = { min_count: pcFileMin }
    if (pcFpsMin != null && pcFpsMin > 0) oracles.fps = { stable_min: pcFpsMin }
    if (Object.keys(oracles).length > 0) criteria.oracles = oracles

    const keywords = pcFaultKeywords
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (keywords.length > 0) criteria.fault_keywords = keywords

    const board: Record<string, any> = {}
    if (pcBoardHost.trim()) board.host = pcBoardHost.trim()
    if (pcBoardPort != null) board.port = pcBoardPort
    if (pcBoardPassword) board.password = pcBoardPassword
    if (pcBoardWorkdir.trim()) board.workdir = pcBoardWorkdir.trim()
    if (Object.keys(board).length > 0) criteria.board = board

    return criteria
  }

  const handleSaveCriteria = async () => {
    if (!projectId) return
    setPcSaving(true)
    try {
      const res = await updateProjectCriteria(projectId, buildProjectCriteria())
      message.success(res.data.gate_mode === 'on'
        ? '已保存：判据参与判定，不达标会直接判 Fail'
        : '已保存：判据只做参考，判定仍交给 AI')
      await loadProjectCriteria(projectId)
      await loadPreview(projectId)
      await loadCredentials(projectId)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '保存项目判据失败')
    } finally {
      setPcSaving(false)
    }
  }

  const loadCredentials = useCallback(async (pid: string) => {
    if (!pid) {
      setCredentials(undefined)
      return
    }
    try {
      setCredentials((await resolveCredentials(pid)).data)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '凭据预览失败')
      setCredentials(undefined)
    }
  }, [])

  /** 导入参考格式板卡 yaml：文件名去掉扩展名作为 boards/<name>.yaml 的文件名 */
  const handleImport = async (file: File) => {
    const name = file.name.replace(/\.(ya?ml)$/i, '')
    if (!name) {
      message.warning('文件名不能为空')
      return
    }
    setImporting(true)
    try {
      const res = await importBoardProfile(name, file, false)
      const issues = res.data.validation.issues
      if (res.data.validation.ok) {
        message.success(`已导入 ${res.data.path}`)
      } else {
        message.warning(`已写入 ${res.data.path}，但有 ${issues.filter((i) => i.level === 'error').length} 个错误`)
      }
      await loadList()
      setSelected(res.data.path)
      await loadFile(res.data.path)
    } catch (e) {
      const resp = e as { response?: { status?: number; data?: { detail?: string } } }
      if (resp.response?.status === 409) {
        message.warning(resp.response.data?.detail || '同名板卡 profile 已存在')
      } else {
        message.error(resp.response?.data?.detail || '导入失败')
      }
    } finally {
      setImporting(false)
    }
  }

  /** 平台 JSON → 骨架 + 判据草稿，只落 _drafts/ */
  const handleGenerate = async () => {
    if (!platformPath.trim() && !streamCmd.trim()) {
      message.warning('请填写平台 JSON 路径')
      return
    }
    setGenerating(true)
    try {
      const res = await generateProfileDraft({
        platform_path: platformPath.trim(),
        name: draftName.trim(),
        host: boardHost.trim(),
      })
      setGenerateResult(res.data)
      message.success(`已生成草稿：${res.data.draft?.path || '（未落盘）'}`)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '生成草稿失败')
    } finally {
      setGenerating(false)
    }
  }

  /** 连板逐位探测，回填 ★ 字段 */
  const handleProbe = async () => {
    if (!streamCmd.trim()) {
      message.warning('请填写起流命令（含 -m 的 mask 组）')
      return
    }
    setProbing(true)
    try {
      const res = await probeProfileBoard({
        skeleton: generateResult?.skeleton,
        platform_path: platformPath.trim(),
        name: draftName.trim(),
        stream_cmd: streamCmd.trim(),
      })
      setProbeResult(res.data)
      const usable = res.data.usable_mask_positions
      if (usable.length > 0) message.success(`可用位：${usable.join('、')}`)
      else message.warning('没有探测到可用位，请看每位的原因')
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '探测失败')
    } finally {
      setProbing(false)
    }
  }

  /** 从历史执行记录筛环境噪音 Fail，给出 threshold / tolerance 建议（只落草稿） */
  const handleTune = async () => {
    setTuning(true)
    try {
      const res = await tuneProfileThresholds({
        limit: 10,
        chapter: projectId || undefined,
        use_ai: true,
        name: draftName.trim() || undefined,
        save: true,
      })
      setTuneResult(res.data)
      if (res.data.suggestions.length > 0) {
        message.success(`建议调整 ${res.data.suggestions.length} 项`)
      } else {
        message.info('没有筛到可调的环境噪音样本')
      }
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '阈值调优失败')
    } finally {
      setTuning(false)
    }
  }

  /** 按差异表单答案生成项目草稿（只落 _drafts/projects/） */
  const handleBuildDiffDraft = async () => {
    setDiffBuilding(true)
    try {
      const res = await buildProfileDiffDraft({
        answers: diffAnswers,
        name: diffName.trim() || undefined,
        save: true,
      })
      setDiffResult(res.data)
      message.success(`草稿已生成：${res.data.draft?.path || '（未落盘）'}`)
      await loadList()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '生成差异草稿失败')
    } finally {
      setDiffBuilding(false)
    }
  }

  /** 把当前项目的多层配置压成一份自包含 YAML */
  const handleExport = async () => {
    setExporting(true)
    try {
      const res = await exportProfile(projectId || '', false)
      setExportResult(res.data)
      setExportOpen(true)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '导出失败')
    } finally {
      setExporting(false)
    }
  }

  /** 从项目 skill 包目录导入配置 */
  const handleImportSkill = async () => {
    const path = skillPath.trim()
    if (!path) {
      message.warning('请先填写 skill 包目录路径')
      return
    }
    setSkillImporting(true)
    try {
      const res = await importProjectSkill({ path, write_board: true, save: true })
      setSkillResult(res.data)
      message.success(`已导入项目 ${res.data.name}`)
      await loadList()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '导入 skill 包失败')
    } finally {
      setSkillImporting(false)
    }
  }

  /** 自然语言描述 → AI 起草项目 profile（AI 不可用则只给确定性骨架） */
  const handleAIGenerate = async () => {
    const description = aiDescription.trim()
    if (!description) {
      message.warning('请先描述项目要求（老化时长、帧率、日志关键字等）')
      return
    }
    setAiGenerating(true)
    try {
      const res = await aiGenerateProfile({
        description,
        name: aiDraftName.trim() || undefined,
        host: aiHost.trim() || undefined,
        layer: 'projects',
        save: true,
        use_ai: true,
      })
      setAiResult(res.data)
      if (res.data.ai.used) {
        message.success('已生成草稿')
      } else {
        message.warning(`未使用 AI：${res.data.ai.error || '未启用'}`)
      }
      if (res.data.saved) await loadList()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '生成配置草稿失败')
    } finally {
      setAiGenerating(false)
    }
  }

  useEffect(() => { loadList() }, [loadList])
  useEffect(() => { if (selected) loadFile(selected) }, [selected, loadFile])

  useEffect(() => {
    listProfileDiffFields()
      .then((res) => setDiffFields(res.data.fields))
      .catch(() => setDiffFields([]))
  }, [])

  useEffect(() => {
    listTestProjects()
      .then((res) => {
        setProjects(res.data)
        if (res.data.length > 0) setProjectId((cur) => cur || res.data[0].project_id)
      })
      .catch(() => setProjects([]))
  }, [])

  useEffect(() => {
    if (projectId === undefined) return
    loadPreview(projectId)
    loadCredentials(projectId)
    loadProjectCriteria(projectId)
  }, [projectId, loadPreview, loadCredentials, loadProjectCriteria])

  const issueColumns = [
    { title: '级别', dataIndex: 'level', width: 90, render: levelTag },
    { title: '问题', dataIndex: 'message' },
    {
      title: '位置',
      dataIndex: 'path',
      width: 300,
      render: (p: string) => (p ? <Text code>{p}</Text> : <Text type="secondary">—</Text>),
    },
  ]

  const mergedRows = useMemo(() => {
    const merged = preview?.merged || {}
    const origins = preview?.origins || {}
    const usage = preview?.keys || {}
    const rows: Array<{
      key: string
      path: string
      label: string
      note?: string
      value: string
      display: string
      origin: string
      applied: boolean
      hint: string
    }> = []
    const walk = (prefix: string, value: any) => {
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        for (const [k, v] of Object.entries(value)) walk(prefix ? `${prefix}.${k}` : k, v)
        return
      }
      const raw = Array.isArray(value) ? JSON.stringify(value) : String(value)
      const described = describePath(prefix)
      const marked = usage[prefix]
      rows.push({
        key: prefix,
        path: prefix,
        label: described.label,
        note: described.note,
        value: raw,
        display: displayValue(prefix, raw),
        origin: origins[prefix] || '',
        // 后端没给标注时按未验证处理，不要假装生效
        applied: marked ? marked.applied : false,
        hint: marked?.hint || '未获得生效状态标注',
      })
    }
    walk('', merged)
    return rows
  }, [preview])

  const errCount = validation?.issues.filter((i) => i.level === 'error').length || 0
  const warnCount = validation?.issues.filter((i) => i.level === 'warning').length || 0

  return (
    <div style={{ padding: 24 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <Title level={4} style={{ margin: 0 }}>
          <SettingOutlined style={{ marginRight: 8 }} />
          平台配置
        </Title>
        <Space>
          <span style={{ color: '#8c8c8c' }}>高级入口</span>
          <Switch checked={advanced} onChange={setAdvanced} size="small" />
          {advanced && (
            <>
              <Button icon={<DownloadOutlined />} loading={exporting} onClick={handleExport}>
                导出为单份配置
              </Button>
              <Upload
                accept=".yaml,.yml"
                showUploadList={false}
                beforeUpload={(file) => { handleImport(file); return false }}
              >
                <Button icon={<ImportOutlined />} loading={importing}>导入板卡 yaml</Button>
              </Upload>
            </>
          )}
          <Button icon={<ReloadOutlined />} onClick={() => { loadList(); loadFile(selected); loadPreview(projectId) }}>
            刷新
          </Button>
        </Space>
      </div>
      <Paragraph type="secondary" style={{ marginBottom: 16 }}>
        日常用法是下面的「项目判据」：直接按项目填帧率、老化时长、故障关键字和板卡连接，
        保存后写进该项目自己的配置，不需要碰 YAML。
        下面的 YAML 编辑器是高级入口，用于成批维护或查看合并结果；
        改 YAML 的产物一律落在
        <Text code>backend/runtime/profiles/_drafts/</Text>
        ，确认后再移入正式层。
      </Paragraph>

      <Card
        title="项目判据"
        size="small"
        style={{ marginBottom: 16 }}
        extra={
          <Space>
            <Select
              style={{ width: 240 }}
              value={projectId}
              onChange={setProjectId}
              placeholder="选择项目"
              options={projects.map((p) => ({ value: p.project_id, label: p.name }))}
            />
            <Button
              icon={<ReloadOutlined />}
              disabled={!projectId}
              onClick={() => { loadProjectCriteria(projectId); loadCredentials(projectId) }}
            >
              读取
            </Button>
            <Button
              type="primary"
              loading={pcSaving}
              disabled={!projectId}
              onClick={handleSaveCriteria}
            >
              保存到项目
            </Button>
          </Space>
        }
      >
        {!projectId ? (
          <Empty description="先选择一个测试项目" />
        ) : (
          <Spin spinning={pcLoading}>
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <Space size={12} wrap align="center">
                <span>判据参与判定</span>
                <Switch
                  checked={pcGate}
                  onChange={setPcGate}
                  checkedChildren="开启"
                  unCheckedChildren="关闭"
                />
                <Tag color={pcGate ? 'orange' : 'default'}>
                  {pcGate
                    ? '不达标直接判 Fail，不再调用 AI（AI 只处理判据管不到的部分）'
                    : '默认：判据只做参考，判定仍交给 AI'}
                </Tag>
                <Tag color={pcSource === 'inline' ? 'blue' : 'default'}>
                  {pcSource === 'inline' ? '当前用表单里的配置' : '当前没有表单配置，按默认规则跑'}
                </Tag>
              </Space>

              <Divider style={{ margin: '4px 0' }} />

              <Space size={16} wrap align="center">
                <span>
                  关键字匹配率 ≥
                  <InputNumber
                    style={{ width: 90, margin: '0 6px' }}
                    min={0}
                    max={100}
                    value={pcThreshold}
                    onChange={(v) => setPcThreshold(v)}
                  />
                  %
                </span>
                <span>
                  老化至少
                  <InputNumber
                    style={{ width: 90, margin: '0 6px' }}
                    min={0}
                    step={1}
                    precision={1}
                    value={pcDurationMinutes}
                    onChange={(v) => setPcDurationMinutes(v)}
                    placeholder="不限制"
                  />
                  分钟
                </span>
                <span>
                  循环至少
                  <InputNumber
                    style={{ width: 80, margin: '0 6px' }}
                    min={0}
                    value={pcLoopRounds}
                    onChange={(v) => setPcLoopRounds(v)}
                    placeholder="不限"
                  />
                  轮
                </span>
                <span>
                  产物至少
                  <InputNumber
                    style={{ width: 80, margin: '0 6px' }}
                    min={0}
                    value={pcFileMin}
                    onChange={(v) => setPcFileMin(v)}
                    placeholder="不限"
                  />
                  个
                </span>
                <span>
                  帧率不低于
                  <InputNumber
                    style={{ width: 90, margin: '0 6px' }}
                    min={0}
                    step={0.5}
                    value={pcFpsMin}
                    onChange={(v) => setPcFpsMin(v)}
                    placeholder="不限"
                  />
                  fps
                </span>
              </Space>

              <div>
                <div style={{ marginBottom: 4 }}>
                  故障关键字（出现即判 Fail，多个用逗号或换行分隔）
                </div>
                <Input.TextArea
                  rows={2}
                  style={{ maxWidth: 720 }}
                  placeholder="例如：CAM_ERR, FUSA error, SENSOR_LOST"
                  value={pcFaultKeywords}
                  onChange={(e) => setPcFaultKeywords(e.target.value)}
                />
              </div>

              <Divider style={{ margin: '4px 0' }}>板卡连接</Divider>

              <Space size={16} wrap align="center">
                <Input
                  style={{ width: 240 }}
                  placeholder="板卡 IP 或 user@IP"
                  value={pcBoardHost}
                  onChange={(e) => setPcBoardHost(e.target.value)}
                />
                <InputNumber
                  style={{ width: 110 }}
                  min={1}
                  max={65535}
                  placeholder="端口"
                  value={pcBoardPort}
                  onChange={(v) => setPcBoardPort(v)}
                />
                <Input.Password
                  style={{ width: 200 }}
                  placeholder="密码"
                  value={pcBoardPassword}
                  onChange={(e) => setPcBoardPassword(e.target.value)}
                />
                <Input
                  style={{ width: 260 }}
                  placeholder="工作目录，如 /root/camera"
                  value={pcBoardWorkdir}
                  onChange={(e) => setPcBoardWorkdir(e.target.value)}
                />
              </Space>

              {credentials && (
                <Space size={8} wrap>
                  <span style={{ color: '#8c8c8c' }}>执行时实际会连：</span>
                  <Tag>
                    {credentials.username ? `${credentials.username}@` : ''}
                    {credentials.host || '（未配置，执行前会用当前 SSH 连接）'}
                    {credentials.host ? `:${credentials.port}` : ''}
                  </Tag>
                  <Tag color={credentials.password_source === 'board' ? 'blue' : 'default'}>
                    密码来源：
                    {credentials.password_source === 'board'
                      ? '本项目配置'
                      : credentials.password_source === 'ssh'
                        ? 'SSH 连接配置'
                        : '内置默认'}
                  </Tag>
                </Space>
              )}

              <Alert
                type="info"
                showIcon
                message="填了才生效，留空沿用默认规则"
                description="所有字段都留空并关闭开关时，与不配置平台配置完全一致（按 defaults 原有规则跑）。配置只存在该项目自己的数据里，不会改动公共默认值。"
              />

              <Collapse
                size="small"
                defaultActiveKey={['impact']}
                items={[{
                  key: 'impact',
                  label: '这些配置影响什么、影响哪些用例',
                  children: (
                    <Space direction="vertical" size={10} style={{ width: '100%' }}>
                      <div style={{ color: '#595959' }}>
                        判定链路：规则前置否决 → AI 判定 → 人工复核。开关关闭时第一步整段不执行。
                      </div>
                      <Table
                        size="small"
                        rowKey="key"
                        pagination={false}
                        dataSource={CRITERIA_IMPACT}
                        columns={CRITERIA_IMPACT_COLUMNS}
                        scroll={{ x: 980 }}
                      />
                      <div style={{ color: '#595959' }}>
                        <div>
                          · 规则只否决不通过：不达标直接判 Fail；达标、或该用例没有对应判据时放行给 AI。
                          Pass 永远来自 AI 或人工，所以阈值填错只会误杀，不会放过。
                        </div>
                        <div>
                          · AI 判定读的是：用例预期结果 + 实际输出（超长从末尾截取）+ 用例描述 + 步骤 + 退出码。
                          用哪个模型、温度多少在 AI 配置里，不在本页。
                        </div>
                      </div>
                    </Space>
                  ),
                }]}
              />
            </Space>
          </Spin>
        )}
      </Card>

      {advanced && (
        <>
      <Spin spinning={loading}>
        <Card
          title="配置文件"
          size="small"
          extra={
            <Select
              style={{ width: 320 }}
              value={selected}
              onChange={setSelected}
              options={fileOptions}
              placeholder="选择 profile"
            />
          }
          style={{ marginBottom: 16 }}
        >
          {!selected ? (
            <Empty description="profiles 目录下还没有配置文件" />
          ) : (
            <Spin spinning={reading}>
              <Space direction="vertical" style={{ width: '100%' }} size={12}>
                <Space size={8} wrap>
                  <Tag>{LAYER_LABEL[validation?.layer || ''] || validation?.layer}</Tag>
                  {validation && (
                    validation.ok ? (
                      <Tag color="green" icon={<CheckCircleOutlined />}>校验通过</Tag>
                    ) : (
                      <Tag color="red" icon={<CloseCircleOutlined />}>{errCount} 个错误</Tag>
                    )
                  )}
                  {warnCount > 0 && (
                    <Tag color="orange" icon={<WarningOutlined />}>{warnCount} 个警告</Tag>
                  )}
                </Space>

                <Input.TextArea
                  value={content}
                  readOnly
                  autoSize={{ minRows: 10, maxRows: 24 }}
                  style={{ fontFamily: 'monospace', fontSize: 12, background: '#fafafa' }}
                />

                {validation && validation.issues.length > 0 ? (
                  <Table
                    rowKey={(r) => `${r.code}:${r.path}:${r.message}`}
                    size="small"
                    pagination={false}
                    columns={issueColumns}
                    dataSource={validation.issues}
                  />
                ) : (
                  <Text type="secondary">未发现问题。</Text>
                )}
              </Space>
            </Spin>
          )}
        </Card>
      </Spin>

      <Card
        title="合并预览"
        size="small"
        extra={
          <Space>
            <Select
              style={{ width: 240 }}
              value={projectId}
              onChange={setProjectId}
              allowClear
              placeholder="不选项目 = 只看默认层"
              options={projects.map((p) => ({
                value: p.project_id,
                label: `${p.name}（${p.project_id}）`,
              }))}
            />
            <Button icon={<ReloadOutlined />} onClick={() => loadPreview(projectId)}>重新计算</Button>
          </Space>
        }
      >
        <Spin spinning={previewLoading}>
          {!preview ? (
            <Empty description="尚未计算合并结果" />
          ) : (
            <Space direction="vertical" style={{ width: '100%' }} size={12}>
              <Space size={8} wrap>
                <Text type="secondary">生效层：</Text>
                {preview.layers.map((l) => <Tag key={l}>{l}</Tag>)}
                {preview.profile && (
                  <Text type="secondary">项目 profile：<Text code>{preview.profile || '默认'}</Text></Text>
                )}
              </Space>

              {preview.skipped.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  message="以下层被跳过（文件缺失或非法），实际生效的是剩余层"
                  description={
                    <ul style={{ margin: 0, paddingLeft: 18 }}>
                      {preview.skipped.map((s) => (
                        <li key={s.path}><Text code>{s.path}</Text> — {s.reason}</li>
                      ))}
                    </ul>
                  }
                />
              )}

              {preview.consumption && preview.consumption.not_applied > 0 && (
                <Alert
                  type="info"
                  showIcon
                  message={
                    `共 ${preview.consumption.total} 个配置项，`
                    + `${preview.consumption.applied} 个真正影响执行，`
                    + `${preview.consumption.not_applied} 个目前不生效`
                  }
                  description={
                    <Space direction="vertical" size={4} style={{ width: '100%' }}>
                      <Text type="secondary">
                        不生效的项改了也不会改变判定结果，下表已用灰色标注。分组：
                      </Text>
                      {Object.entries(preview.consumption.groups).map(([top, paths]) => (
                        <div key={top}>
                          <Tag>{top}</Tag>
                          <Text type="secondary" style={{ fontSize: 12 }}>
                            {paths.length} 项，例如 <code>{paths[0]}</code>
                          </Text>
                        </div>
                      ))}
                    </Space>
                  }
                />
              )}

              <Table
                rowKey="key"
                size="small"
                pagination={false}
                scroll={{ y: 420 }}
                dataSource={mergedRows}
                onRow={(row) => ({
                  // 不生效的行压暗，一眼能看出哪些改了没用
                  style: row.applied ? undefined : { opacity: 0.55 },
                })}
                columns={[
                  {
                    title: '生效',
                    dataIndex: 'applied',
                    width: 74,
                    filters: [
                      { text: '影响执行', value: true },
                      { text: '不生效', value: false },
                    ],
                    onFilter: (value, row) => row.applied === value,
                    render: (applied: boolean, row) => (
                      <Tooltip title={row.hint}>
                        {applied ? (
                          <Tag color="green">生效</Tag>
                        ) : (
                          <Tag color="default">不生效</Tag>
                        )}
                      </Tooltip>
                    ),
                  },
                  {
                    title: '配置项',
                    dataIndex: 'label',
                    width: 300,
                    render: (label: string, row) => (
                      <div>
                        <div>{label}</div>
                        {row.note && (
                          <Text type="secondary" style={{ fontSize: 12 }}>{row.note}</Text>
                        )}
                        <div>
                          <Text type="secondary" style={{ fontSize: 11 }}>
                            <code>{row.path}</code>
                          </Text>
                        </div>
                      </div>
                    ),
                  },
                  {
                    title: '生效值',
                    dataIndex: 'display',
                    render: (display: string, row) => (
                      <Tooltip title={row.display === row.value ? undefined : `原始值：${row.value}`}>
                        <span>{display}</span>
                      </Tooltip>
                    ),
                  },
                  {
                    title: '来源',
                    dataIndex: 'origin',
                    width: 220,
                    render: (o: string) => (
                      <Tooltip title={o || '所有层都没有设置，使用内置默认'}>
                        <Tag color={o === 'defaults.yaml' ? undefined : 'blue'}>
                          {originLabel(o)}
                        </Tag>
                      </Tooltip>
                    ),
                  },
                ]}
              />
            </Space>
          )}
        </Spin>
      </Card>

      <Card
        title="差异表单"
        size="small"
        style={{ marginTop: 16 }}
        extra={
          <Space>
            <Input
              style={{ width: 200 }}
              placeholder="草稿名（可选）"
              value={diffName}
              onChange={(e) => setDiffName(e.target.value)}
            />
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={diffBuilding}
              onClick={handleBuildDiffDraft}
            >
              生成项目草稿
            </Button>
          </Space>
        }
      >
        <Paragraph type="secondary" style={{ marginBottom: 12 }}>
          只回答业务问题，不用管 YAML 路径。留空的项表示沿用全局默认；填完点「生成项目草稿」，
          后端会翻译成 <Text code>oracles</Text> / <Text code>criterion_mapping</Text> 的差异项，
          写入 <Text code>_drafts/projects/</Text>，不会改动正式文件。
          百分比按 0~100 填（填 70 即 0.7），时长按秒填。
        </Paragraph>
        <Space direction="vertical" style={{ width: '100%' }} size={10}>
          {diffFields.map((f) => (
            <div key={f.key} style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div style={{ width: 260 }}>
                <div>{f.label}</div>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  <code>{f.path}</code>
                </Text>
              </div>
              <div style={{ width: 200 }}>
                {f.kind === 'select' || f.kind === 'text' ? (
                  <Input
                    placeholder={f.help}
                    value={(diffAnswers[f.key] as string) ?? ''}
                    onChange={(e) => setDiffAnswers((cur) => ({ ...cur, [f.key]: e.target.value }))}
                  />
                ) : (
                  <InputNumber
                    style={{ width: '100%' }}
                    min={0}
                    max={f.kind === 'percent' ? 100 : undefined}
                    placeholder={f.help}
                    value={diffAnswers[f.key] as number | null}
                    onChange={(v) => setDiffAnswers((cur) => ({ ...cur, [f.key]: v }))}
                  />
                )}
              </div>
              <Text type="secondary" style={{ fontSize: 12 }}>{f.unit || ''}</Text>
              <Text type="secondary" style={{ fontSize: 12 }}>{f.help || ''}</Text>
            </div>
          ))}
        </Space>

        {diffResult && (
          <Alert
            style={{ marginTop: 12 }}
            type={diffResult.issues.length > 0 ? 'warning' : 'success'}
            showIcon
            message={`已生成草稿：${diffResult.draft?.path || '（未落盘）'}`}
            description={
              <Space direction="vertical" size={4}>
                <span>写入 {Object.keys(diffResult.overrides).length} 个顶层差异项</span>
                {diffResult.issues.map((i) => (
                  <Text key={`${i.code}-${i.path}`} type="warning">
                    {i.message}（<code>{i.path}</code>）
                  </Text>
                ))}
                {diffResult.pending_fields.length > 0 && (
                  <span>
                    仍需实测：
                    {diffResult.pending_fields.map((p) => <Tag key={p}>{p}</Tag>)}
                  </span>
                )}
              </Space>
            }
          />
        )}
      </Card>

      <Card
        title="AI 起草配置"
        size="small"
        style={{ marginTop: 16 }}
        extra={
          <Button
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={aiGenerating}
            onClick={handleAIGenerate}
          >
            生成草稿
          </Button>
        }
      >
        <Paragraph type="secondary" style={{ marginBottom: 12 }}>
          描述项目要求（例如“前视相机 8 小时老化无 ERROR，帧率不低于 30fps”），
          AI 据此起一份判据草稿，落 <Text code>_drafts/projects/</Text> 且必须先通过校验。
          AI <b>不会</b>编造 mask 位、板卡 IP 这类物理事实 ——
          这些一律留 <Text code>{PENDING_MARK}</Text> 待实测。
        </Paragraph>
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Input.TextArea
            rows={3}
            style={{ width: 620 }}
            placeholder="项目/板卡说明：老化时长、帧率要求、必须出现的日志关键字…"
            value={aiDescription}
            onChange={(e) => setAiDescription(e.target.value)}
          />
          <Space size={8} wrap>
            <Input
              style={{ width: 300 }}
              placeholder="草稿名（留空 = draft）"
              value={aiDraftName}
              onChange={(e) => setAiDraftName(e.target.value)}
            />
            <Input
              style={{ width: 260 }}
              placeholder="板卡 IP（人工填，可选）"
              value={aiHost}
              onChange={(e) => setAiHost(e.target.value)}
            />
          </Space>
        </Space>
        {aiResult && (
          <Alert
            style={{ marginTop: 12 }}
            type={aiResult.ai.used ? 'success' : 'warning'}
            showIcon
            message={
              aiResult.ai.used
                ? `AI 已起草（${aiResult.ai.model || '未知模型'}，${aiResult.ai.tokens ?? 0} tokens）`
                : `未使用 AI：${aiResult.ai.error || '未启用'}（已给出确定性骨架）`
            }
            description={
              <Space direction="vertical" size={4} style={{ width: '100%' }}>
                <span>
                  草稿：<Text code>{aiResult.saved?.path || '（未写盘）'}</Text>
                  {aiResult.save_error && <Text type="danger"> {aiResult.save_error}</Text>}
                </span>
                {aiResult.dropped_keys.length > 0 && (
                  <span>
                    已丢弃 AI 臆造的键：
                    {aiResult.dropped_keys.map((k) => <Tag key={k}>{k}</Tag>)}
                  </span>
                )}
                {aiResult.pending_fields.length > 0 && (
                  <span>
                    仍需实测：
                    {aiResult.pending_fields.map((p) => <Tag key={p}>{p}</Tag>)}
                  </span>
                )}
                {aiResult.validation && !aiResult.validation.ok && (
                  <span>
                    校验未过：
                    {aiResult.validation.issues
                      .filter((i) => i.level === 'error')
                      .map((i) => <div key={i.code + i.path}>{i.message}</div>)}
                  </span>
                )}
                {aiResult.ai.notes && <Text type="secondary">{aiResult.ai.notes}</Text>}
              </Space>
            }
          />
        )}
      </Card>

      <Card
        title="项目 skill 包导入"
        size="small"
        style={{ marginTop: 16 }}
        extra={
          <Button
            type="primary"
            icon={<ImportOutlined />}
            loading={skillImporting}
            onClick={handleImportSkill}
          >
            导入
          </Button>
        }
      >
        <Paragraph type="secondary" style={{ marginBottom: 12 }}>
          一个项目一个目录，内含 <Text code>skill.yaml</Text>，可选
          <Text code>board.yaml</Text> / <Text code>criteria.yaml</Text> /
          <Text code>defaults.yaml</Text>。导入后项目 profile 落
          <Text code>_drafts/projects/</Text>。包里没写的 mask 位只登记为待实测，不会编造。
        </Paragraph>
        <Input
          style={{ width: 620 }}
          placeholder="包目录绝对路径，例如 /home/me/skills/chery"
          value={skillPath}
          onChange={(e) => setSkillPath(e.target.value)}
        />
        {skillResult && (
          <Alert
            style={{ marginTop: 12 }}
            type={skillResult.warnings.length > 0 ? 'warning' : 'success'}
            showIcon
            message={`已导入项目 ${skillResult.name}`}
            description={
              <Space direction="vertical" size={4}>
                <span>项目草稿：<Text code>{skillResult.draft?.path || '（未落盘）'}</Text></span>
                {skillResult.board_draft && (
                  <span>板卡草稿：<Text code>{skillResult.board_draft.path}</Text></span>
                )}
                {skillResult.pending_fields.length > 0 && (
                  <span>
                    仍需实测：
                    {skillResult.pending_fields.map((p) => <Tag key={p}>{p}</Tag>)}
                  </span>
                )}
                {skillResult.warnings.map((w) => (
                  <Text key={w} type="warning">{w}</Text>
                ))}
              </Space>
            }
          />
        )}
      </Card>

      <Card
        title="生成草稿与探测回填"
        size="small"
        style={{ marginTop: 16 }}
        extra={
          <Space>
            <Button
              type="primary"
              icon={<FileAddOutlined />}
              loading={generating}
              onClick={handleGenerate}
            >
              生成草稿
            </Button>
            <Button
              icon={<ExperimentOutlined />}
              loading={probing}
              onClick={handleProbe}
            >
              探测回填
            </Button>
            <Button
              icon={<SlidersOutlined />}
              loading={tuning}
              onClick={handleTune}
            >
              阈值调优
            </Button>
          </Space>
        }
      >
        <Paragraph type="secondary" style={{ marginBottom: 12 }}>
          生成只做确定性部分（连接、组件型号、判据类型）；哪些 mask 位真能起流必须实测，
          草稿里一律留 <Text code>{PENDING_MARK}</Text> 占位。产物写入
          <Text code>backend/runtime/profiles/_drafts/</Text>
          ，同名不覆盖，人工确认后再移入正式层。
        </Paragraph>

        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <Space wrap size={8}>
            <Input
              style={{ width: 420 }}
              placeholder="平台 JSON 路径（*_platform.json）"
              value={platformPath}
              onChange={(e) => setPlatformPath(e.target.value)}
            />
            <Input
              style={{ width: 180 }}
              placeholder="草稿名"
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
            />
            <Input
              style={{ width: 160 }}
              placeholder="板卡 IP（可空）"
              value={boardHost}
              onChange={(e) => setBoardHost(e.target.value)}
            />
          </Space>
          <Input
            style={{ width: '100%', maxWidth: 720 }}
            placeholder='起流命令，含 mask 组，例如 -c test -m "0x0001 0 0x0010 0" -p 4'
            value={streamCmd}
            onChange={(e) => setStreamCmd(e.target.value)}
          />

          {generateResult && (
            <Alert
              type="info"
              showIcon
              message={`已生成草稿：${generateResult.draft?.path || '（未落盘）'}`}
              description={
                <Space direction="vertical" size={4}>
                  <span>
                    组件：解串器 <Text code>{generateResult.skeleton?.components?.deserializer || '—'}</Text>
                    ，串行器 <Text code>{generateResult.skeleton?.components?.serializer || '—'}</Text>
                  </span>
                  <span>
                    待实测字段：{generateResult.pending_fields.length > 0
                      ? generateResult.pending_fields.map((f) => <Tag key={f}>{f}</Tag>)
                      : <Text type="secondary">无</Text>}
                  </span>
                  <span>
                    判据：{Object.keys(generateResult.criteria?.criterion_mapping || {}).join('、') || '—'}
                    （用例 {generateResult.criteria?.total_cases ?? 0} 条）
                  </span>
                  {generateResult.criteria?.warnings?.map((w) => (
                    <Text key={w} type="warning">{w}</Text>
                  ))}
                </Space>
              }
            />
          )}

          {probeResult && (
            <Alert
              type={probeResult.usable_mask_positions.length > 0 ? 'success' : 'warning'}
              showIcon
              message={`探测完成（${probeResult.probe.probed_at}）：可用位 ${probeResult.usable_mask_positions.join('、') || '无'}`}
              description={
                <Space direction="vertical" size={4}>
                  <span>
                    {Object.entries(probeResult.mask_positions).map(([pos, r]) => (
                      <Tag key={pos} color={r.status === 'usable' ? 'green' : 'red'}>
                        第 {pos} 位 {r.status === 'usable' ? '可用' : r.note}
                      </Tag>
                    ))}
                  </span>
                  {probeResult.draft && <Text code>{probeResult.draft.path}</Text>}
                </Space>
              }
            />
          )}

          {tuneResult && (
            <Alert
              type={tuneResult.suggestions.length > 0 ? 'info' : 'success'}
              showIcon
              message={
                tuneResult.suggestions.length > 0
                  ? `阈值调优：${tuneResult.suggestions.length} 条建议（来源：${tuneResult.source === 'ai' ? 'AI' : '本地统计'}，样本 ${tuneResult.sample_count} 条）`
                  : `阈值调优：未发现可调的环境噪音样本（样本 ${tuneResult.sample_count} 条）`
              }
              description={
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  {tuneResult.note && <Text type="secondary">{tuneResult.note}</Text>}
                  {tuneResult.suggestions.map((s, i) => (
                    <div key={`${s.criterion}-${s.key}-${i}`}>
                      <Text code>{s.criterion}</Text>{' '}
                      <Text>{s.key}</Text>{' '}
                      <Text delete={s.current !== undefined}>{s.current ?? '—'}</Text>
                      {' → '}
                      <Text strong>{s.proposed}</Text>{' '}
                      <Tag color={s.confidence === 'high' ? 'green' : s.confidence === 'low' ? 'orange' : 'blue'}>
                        {s.confidence}
                      </Tag>
                      <Text type="secondary">（样本 {s.sample_count}）</Text>
                      <div>
                        <Text type="secondary">{s.reason}</Text>
                      </div>
                    </div>
                  ))}
                  {tuneResult.draft && <Text code>{tuneResult.draft.path}</Text>}
                </Space>
              }
            />
          )}
        </Space>
      </Card>
        </>
      )}

      <Modal
        open={exportOpen}
        onCancel={() => setExportOpen(false)}
        width={760}
        title="单份配置导出"
        footer={
          <Space>
            <Button
              icon={<CopyOutlined />}
              onClick={() => {
                const text = exportResult ? dumpYaml(exportResult.profile) : ''
                if (!text) return
                navigator.clipboard?.writeText(text)
                  .then(() => message.success('已复制到剪贴板'))
                  .catch(() => message.error('复制失败，请手动选中'))
              }}
            >
              复制
            </Button>
            <Button type="primary" onClick={() => setExportOpen(false)}>关闭</Button>
          </Space>
        }
      >
        {exportResult ? (
          <Space direction="vertical" style={{ width: '100%' }} size={8}>
            <Text type="secondary">
              合并自 {exportResult.layers.join(' → ')}
              {exportResult.skipped.length > 0 && (
                <>
                  ，跳过 {exportResult.skipped.length} 层：
                  {exportResult.skipped.map((s) => (
                    <Tag key={`${s.path}:${s.reason}`} color="orange">{s.path}</Tag>
                  ))}
                </>
              )}
              。这份 YAML 是自包含的，放到任意一处都能单独生效。
            </Text>
            <pre
              style={{
                maxHeight: 460, overflow: 'auto', margin: 0, padding: 12,
                background: 'rgba(127,127,127,0.08)', borderRadius: 6, fontSize: 12,
              }}
            >
              {dumpYaml(exportResult.profile)}
            </pre>
          </Space>
        ) : (
          <Empty description="还没有导出结果" />
        )}
      </Modal>
    </div>
  )
}
