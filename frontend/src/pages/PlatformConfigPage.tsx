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
  Alert, Button, Card, Empty, Input, InputNumber, Modal, Select, Space, Spin, Table, Tag, Tooltip,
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
} from '../api/profileApi'
import type {
  BoardCredentials, CredentialSource, ProfileDiffField, ProfileDiffDraftResponse,
  ProfileExportResponse, ProfileGenerateResponse, ProfileIssue, ProfileListResponse,
  ProfileProbeResponse, ProfileResolveResponse, ProfileSkillImportResponse,
  ProfileTuneResponse, ProfileValidation,
} from '../api/profileApi'
import { listTestProjects, type TestProjectSummary } from '../api/testProjectApi'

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

const SOURCE_LABEL: Record<CredentialSource, string> = {
  board: '板卡', ssh: 'SSH 配置', default: '默认值',
}

function sourceLabel(s: CredentialSource | undefined) {
  return s ? SOURCE_LABEL[s] || s : '—'
}

interface CredentialRow {
  key: string
  target: string
  host: string
  host_source: CredentialSource
  user: string
  password: string
  password_source: CredentialSource
  dir: string
}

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
  const [credLoading, setCredLoading] = useState(false)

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

  const loadCredentials = useCallback(async (pid: string) => {
    if (!pid) {
      setCredentials(undefined)
      return
    }
    setCredLoading(true)
    try {
      setCredentials((await resolveCredentials(pid)).data)
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      message.error(detail || '凭据预览失败')
      setCredentials(undefined)
    } finally {
      setCredLoading(false)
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
  }, [projectId, loadPreview, loadCredentials])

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
    const rows: Array<{
      key: string
      path: string
      label: string
      note?: string
      value: string
      display: string
      origin: string
    }> = []
    const walk = (prefix: string, value: any) => {
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        for (const [k, v] of Object.entries(value)) walk(prefix ? `${prefix}.${k}` : k, v)
        return
      }
      const raw = Array.isArray(value) ? JSON.stringify(value) : String(value)
      const described = describePath(prefix)
      rows.push({
        key: prefix,
        path: prefix,
        label: described.label,
        note: described.note,
        value: raw,
        display: displayValue(prefix, raw),
        origin: origins[prefix] || '',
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
          <Button icon={<ReloadOutlined />} onClick={() => { loadList(); loadFile(selected); loadPreview(projectId) }}>
            刷新
          </Button>
        </Space>
      </div>
      <Paragraph type="secondary" style={{ marginBottom: 16 }}>
        平台差异只写在 YAML 里：默认层给所有项目兜底，板卡层描述硬件能力，项目层只覆盖差异项。
        不想手写 YAML 时可以用下面的「差异表单」按业务问题填，或者导入项目 skill 包；
        产物一律落在
        <Text code>backend/runtime/profiles/_drafts/</Text>
        ，确认后再移入正式层。
      </Paragraph>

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

              <Table
                rowKey="key"
                size="small"
                pagination={false}
                scroll={{ y: 420 }}
                dataSource={mergedRows}
                columns={[
                  {
                    title: '配置项',
                    dataIndex: 'label',
                    width: 320,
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
        title="连接凭据预览"
        size="small"
        style={{ marginTop: 16 }}
        extra={
          <Space>
            <Text type="secondary">密码：板卡 profile 明文优先，留空回落当前会话 SSH 配置</Text>
            <Button icon={<ReloadOutlined />} onClick={() => loadCredentials(projectId)}>重新计算</Button>
          </Space>
        }
      >
        <Spin spinning={credLoading}>
          {!credentials ? (
            <Empty description={projectId ? '尚未计算凭据' : '选择一个项目查看其实际连接凭据'} />
          ) : (
            <Space direction="vertical" style={{ width: '100%' }} size={12}>
              <Space size={8} wrap>
                <Text type="secondary">项目 profile：</Text>
                <Text code>{credentials.profile || '默认'}</Text>
                <Text type="secondary">板卡 profile：</Text>
                <Text code>{credentials.board_profile || '未引用'}</Text>
                {credentials.middle_feature_enabled
                  ? <Tag color="geekblue">启用跳板机</Tag>
                  : <Tag>直连板卡</Tag>}
              </Space>

              <Table<CredentialRow>
                rowKey="key"
                size="small"
                pagination={false}
                dataSource={[
                  {
                    key: 'board',
                    target: '板卡',
                    host: `${credentials.host}:${credentials.port}`,
                    host_source: credentials.host_source,
                    user: credentials.username,
                    password: credentials.password,
                    password_source: credentials.password_source,
                    dir: credentials.workdir,
                  },
                  ...(credentials.middle
                    ? [{
                        key: 'middle',
                        target: '跳板机',
                        host: `${credentials.middle.host}:${credentials.middle.port}`,
                        host_source: credentials.middle.host_source,
                        user: credentials.middle.username,
                        password: credentials.middle.password,
                        password_source: credentials.middle.password_source,
                        dir: credentials.middle.dir,
                      }]
                    : []),
                ]}
                columns={[
                  { title: '目标', dataIndex: 'target', width: 100 },
                  {
                    title: '地址',
                    dataIndex: 'host',
                    width: 200,
                    render: (v: string, r) => (
                      <Space size={4}>
                        <Text code>{v || '—'}</Text>
                        <Tooltip title={`host 来源：${sourceLabel(r.host_source)}`}>
                          <Tag color={r.host_source === 'board' ? 'blue' : undefined}>{sourceLabel(r.host_source)}</Tag>
                        </Tooltip>
                      </Space>
                    ),
                  },
                  { title: '用户', dataIndex: 'user', width: 140 },
                  {
                    title: '密码',
                    dataIndex: 'password',
                    render: (v: string, r) => (
                      <Space size={4}>
                        <Text code>{v ? '已设置' : '未设置'}</Text>
                        <Tag color={r.password_source === 'board' ? 'green' : undefined}>
                          {sourceLabel(r.password_source)}
                        </Tag>
                      </Space>
                    ),
                  },
                  { title: '工作目录', dataIndex: 'dir', render: (v) => <Text code>{v || '—'}</Text> },
                ]}
              />

              {!credentials.password && (
                <Alert
                  type="warning"
                  showIcon
                  message="板卡密码为空"
                  description="板卡 profile 未写 password，且当前会话 SSH 配置里也没有密码，连接前请补一处。"
                />
              )}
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
