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
  Alert, Button, Card, Empty, Input, Select, Space, Spin, Table, Tag, Tooltip, Typography, Upload, message,
} from 'antd'
import {
  CheckCircleOutlined, CloseCircleOutlined, ExperimentOutlined, FileAddOutlined, ImportOutlined,
  ReloadOutlined, SettingOutlined, SlidersOutlined, WarningOutlined,
} from '@ant-design/icons'
import {
  listProfiles, getProfile, resolveProfile, importBoardProfile, resolveCredentials,
  generateProfileDraft, probeProfileBoard, tuneProfileThresholds,
} from '../api/profileApi'
import type {
  BoardCredentials, CredentialSource, ProfileGenerateResponse, ProfileIssue, ProfileListResponse,
  ProfileProbeResponse, ProfileTuneResponse, ProfileValidation, ProfileResolveResponse,
} from '../api/profileApi'
import { listTestProjects, type TestProjectSummary } from '../api/testProjectApi'

const { Title, Paragraph, Text } = Typography

/** 与 backend/app/core/profile_gen.py 的 PENDING_MARK 保持一致 */
const PENDING_MARK = '<★需实测>'

const LAYER_LABEL: Record<string, string> = {
  defaults: '默认层',
  projects: '项目层',
  boards: '板卡层',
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

  useEffect(() => { loadList() }, [loadList])
  useEffect(() => { if (selected) loadFile(selected) }, [selected, loadFile])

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
    const rows: Array<{ key: string; path: string; value: string; origin: string }> = []
    const walk = (prefix: string, value: any) => {
      if (value && typeof value === 'object' && !Array.isArray(value)) {
        for (const [k, v] of Object.entries(value)) walk(prefix ? `${prefix}.${k}` : k, v)
        return
      }
      rows.push({
        key: prefix,
        path: prefix,
        value: Array.isArray(value) ? JSON.stringify(value) : String(value),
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
        当前阶段为只读校验，修改配置请直接编辑
        <Text code>backend/runtime/profiles/</Text>
        下的文件，保存后点刷新。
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
                  { title: '配置项', dataIndex: 'path', width: 380, render: (p: string) => <Text code>{p}</Text> },
                  { title: '生效值', dataIndex: 'value' },
                  {
                    title: '来源',
                    dataIndex: 'origin',
                    width: 220,
                    render: (o: string) => (
                      <Tooltip title={o === 'defaults.yaml' ? '默认层兜底' : '被更具体的层覆盖'}>
                        <Tag color={o === 'defaults.yaml' ? undefined : 'blue'}>{o || '—'}</Tag>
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
    </div>
  )
}
