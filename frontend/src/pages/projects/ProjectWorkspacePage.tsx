/**
 * 项目工作台（P4 + UI 修复方案 P1 1-5 / 1-6）。
 *
 * 路由 /projects/:projectId/:stage?（stage ∈ swe1..swe6 | trace）。
 * 顶部常驻六阶段 stepper，内容区复用现有阶段组件：
 *  - swe1/swe2/swe3：Swe1Step / Swe2Step / Swe3Step
 *  - swe4/swe5：绑定测试目录 + 只读用例概览 + 「去执行」跳转执行工作台
 *  - swe6：用例资产页（CaseGenPage + 用例版本管理 + 最近执行结果 + 「去执行」）
 *  - trace：ProjectTracePage
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  Alert, Breadcrumb, Button, Card, Checkbox, Col, Empty, Input, Modal, Radio, Row, Select,
  Space, Spin, Statistic, Steps, Table, Tag, Tooltip, Typography, Upload, message,
} from 'antd'
import {
  ArrowLeftOutlined, CheckCircleFilled, ClockCircleFilled, CloseCircleFilled, ExportOutlined,
  FolderOpenOutlined, MinusCircleOutlined, PlayCircleOutlined, ReloadOutlined,
  SaveOutlined, SettingOutlined, UploadOutlined,
} from '@ant-design/icons'
import Swe1Step from '../../components/aspice/Swe1Step'
import Swe2Step from '../../components/aspice/Swe2Step'
import Swe3Step from '../../components/aspice/Swe3Step'
import CaseGenPage from '../casegen/CaseGenPage'
import ProjectTracePage from './ProjectTracePage'
import StageVersionBar from '../../components/StageVersionBar'
import type { StageVersionStage } from '../../api/stageVersionApi'
import {
  bindIntegrationRoot, bindUnitRoot, getProjectScope, getProjectSummaryOne, listProjectSummaries,
  updateProjectScope, type ProjectSummary,
} from '../../api/projectApi'
import { getCases } from '../../api/axios'
import {
  getAspiceProject, getAspiceProjectInfo, saveAspiceProject, saveSwe3,
} from '../../api/aspiceApi'
import {
  deleteProjectCaseVersion, listProjectCaseVersions, loadCasesFromProject,
  saveCasesToProject, uploadProjectExcel,
} from '../../api/testProjectApi'
import { scanUnitTestTree } from '../../api/casegenApi'
import { scanIntegrationTestTree } from '../../api/integrationApi'
import { listRuns } from '../../api/historyApi'
import type { TestRun } from '../../types/history'
import { createDefaultAspice, useAspiceStore } from '../../stores/useAspiceStore'
import { useStore } from '../../stores/useStore'
import {
  STAGE_KEYS, STAGE_LABELS, stageStatusMeta, runStatusColor, runStatusLabel, type StageKey,
} from '../../constants/stageStatus'
import {
  buildScope, firstEnabledStage, getLastStage, rememberLastProject, rememberLastStage,
  stageStatText,
} from './projectHelpers'

const { Text, Title } = Typography

const TRACE_STAGE = 'trace'
const ALL_STAGES: string[] = [...STAGE_KEYS, TRACE_STAGE]

function errorDetail(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}

interface ScanSummary {
  caseCount: number
  reportCount: number
  passed: number
  failed: number
}

export default function ProjectWorkspacePage() {
  const { projectId = '', stage: rawStage } = useParams<{ projectId: string; stage?: string }>()
  const navigate = useNavigate()
  const stage = rawStage && ALL_STAGES.includes(rawStage) ? rawStage : ''

  const [summary, setSummary] = useState<ProjectSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [versions, setVersions] = useState<string[]>([])
  const [activeVersion, setActiveVersion] = useState('')
  const [newVersion, setNewVersion] = useState('')
  const [savingVersion, setSavingVersion] = useState(false)
  const [uploadingExcel, setUploadingExcel] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [scopeEnabled, setScopeEnabled] = useState<StageKey[]>([...STAGE_KEYS])
  const [tracePolicy, setTracePolicy] = useState('loose')
  const [savingSettings, setSavingSettings] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [dismissedWarnings, setDismissedWarnings] = useState<string[]>([])
  const [allProjects, setAllProjects] = useState<ProjectSummary[]>([])
  const [recentRuns, setRecentRuns] = useState<TestRun[]>([])
  const [recentRunsLoading, setRecentRunsLoading] = useState(false)
  const [scanInfo, setScanInfo] = useState<ScanSummary | null>(null)
  const [scanLoading, setScanLoading] = useState(false)
  const [scanError, setScanError] = useState('')

  const aspiceStore = useAspiceStore()
  const [aspiceLoading, setAspiceLoading] = useState(false)
  const [savingAspice, setSavingAspice] = useState(false)
  const [aspiceReloadToken, setAspiceReloadToken] = useState(0)
  const [stageVersionKey, setStageVersionKey] = useState(0)

  const [bindInput, setBindInput] = useState('')
  const [binding, setBinding] = useState(false)

  const testCaseCount = useStore((s) => s.testCases.length)

  const isAspiceStage = stage === 'swe1' || stage === 'swe2' || stage === 'swe3'
  const stageStat = stage && stage !== TRACE_STAGE ? summary?.stages?.[stage] : undefined
  const isValidStage = stage !== ''
  const meta = stageStatusMeta(stageStat?.status)
  const boundRoot = (stage === 'swe4' || stage === 'swe5')
    ? String(stageStat?.stats?.test_root || '')
    : ''

  const refresh = useCallback(async (showLoading = false) => {
    if (!projectId) return
    if (showLoading) setLoading(true)
    try {
      const [sumRes, verRes] = await Promise.all([
        getProjectSummaryOne(projectId),
        listProjectCaseVersions(projectId).catch(() => ({ data: { versions: [], active: '' } })),
      ])
      setSummary(sumRes.data)
      const v = verRes.data
      setVersions(v.versions || [])
      setActiveVersion(v.active || v.versions?.[0] || '')
      setLoadError('')
    } catch (e) {
      setSummary(null)
      setLoadError(errorDetail(e, '加载项目失败'))
    } finally {
      setLoading(false)
    }
  }, [projectId])

  useEffect(() => {
    void refresh(true)
  }, [refresh])

  // 记住最近打开的项目（供顶栏「项目」Tab / 侧栏「当前项目」恢复）
  useEffect(() => {
    if (projectId) rememberLastProject(projectId)
  }, [projectId])

  useEffect(() => {
    if (projectId && summary) rememberLastProject(projectId, summary.name)
  }, [projectId, summary])

  // 项目切换下拉候选
  useEffect(() => {
    let alive = true
    listProjectSummaries()
      .then((res) => { if (alive) setAllProjects(res.data.projects || []) })
      .catch(() => { if (alive) setAllProjects([]) })
    return () => { alive = false }
  }, [projectId])

  // 未指定阶段 / 阶段非法：跳到上次停留的阶段（启用时），否则第一个启用阶段
  useEffect(() => {
    if (loading || !summary || isValidStage) return
    const last = getLastStage(projectId)
    const enabled = (s: string) => s === TRACE_STAGE || (summary.scope?.[s]?.enabled !== false)
    const target = last && last !== TRACE_STAGE && enabled(last)
      ? last
      : firstEnabledStage(summary.scope)
    navigate(`/projects/${projectId}/${target}`, { replace: true })
  }, [loading, summary, isValidStage, projectId, navigate])

  useEffect(() => {
    if (stage) rememberLastStage(projectId, stage)
  }, [projectId, stage])

  useEffect(() => {
    setDismissedWarnings([])
  }, [projectId, stage])

  // SWE.1~3：加载 ASPICE 数据到 store（与 AspiceWizardPage 同逻辑）
  // aspiceReloadToken > 0 时强制重读（激活阶段版本后工作副本已变）
  useEffect(() => {
    if (!isAspiceStage || !projectId) return
    const cur = useAspiceStore.getState()
    if (aspiceReloadToken === 0 && cur.projectId === projectId && cur.aspice) return
    let alive = true
    setAspiceLoading(true)
    Promise.all([getAspiceProjectInfo(projectId), getAspiceProject(projectId)])
      .then(([infoRes, aspiceRes]) => {
        if (!alive) return
        const base = createDefaultAspice()
        useAspiceStore.getState().setProject(projectId, infoRes.data.name, {
          ...base,
          ...aspiceRes.data,
          swe1: { ...base.swe1, ...aspiceRes.data.swe1 },
          swe2: { ...base.swe2, ...aspiceRes.data.swe2 },
          swe3: { ...base.swe3!, ...(aspiceRes.data.swe3 || {}) },
        })
      })
      .catch(() => {
        if (alive) message.error('加载 ASPICE 数据失败')
      })
      .finally(() => {
        if (alive) {
          setAspiceLoading(false)
          if (aspiceReloadToken !== 0) setAspiceReloadToken(0)
        }
      })
    return () => {
      alive = false
    }
  }, [isAspiceStage, projectId, aspiceReloadToken])

  // 绑定目录输入框与当前绑定同步
  useEffect(() => {
    setBindInput(boundRoot)
  }, [boundRoot, stage])

  // SWE.4/5：只读扫描项目绑定的测试目录，展示用例概览
  useEffect(() => {
    if ((stage !== 'swe4' && stage !== 'swe5') || !boundRoot) {
      setScanInfo(null)
      setScanError('')
      setScanLoading(false)
      return
    }
    let alive = true
    setScanLoading(true)
    setScanError('')
    const scan = stage === 'swe4' ? scanUnitTestTree : scanIntegrationTestTree
    scan(boundRoot)
      .then((res) => {
        if (!alive) return
        const t = res.data.totals
        setScanInfo({
          caseCount: t.case_count,
          reportCount: t.report_count,
          passed: t.passed,
          failed: t.failed,
        })
      })
      .catch((e) => {
        if (alive) {
          setScanInfo(null)
          setScanError(errorDetail(e, '扫描测试目录失败'))
        }
      })
      .finally(() => {
        if (alive) setScanLoading(false)
      })
    return () => { alive = false }
  }, [stage, boundRoot])

  // SWE.6：加载最近执行结果（按项目过滤）
  useEffect(() => {
    if (stage !== 'swe6' || !projectId) {
      setRecentRuns([])
      return
    }
    let alive = true
    setRecentRunsLoading(true)
    listRuns(5, 0, projectId)
      .then((res) => { if (alive) setRecentRuns(res.data.runs || []) })
      .catch(() => { if (alive) setRecentRuns([]) })
      .finally(() => { if (alive) setRecentRunsLoading(false) })
    return () => { alive = false }
  }, [stage, projectId, summary?.last_run_at])

  const goStage = (target: string) => {
    navigate(`/projects/${projectId}/${target}`)
  }

  const handleSwitchProject = (nextId: string) => {
    if (!nextId || nextId === projectId) return
    const proj = allProjects.find((p) => p.project_id === nextId)
    rememberLastProject(nextId, proj?.name)
    navigate(`/projects/${nextId}${stage ? `/${stage}` : ''}`)
  }

  const nextStage = useMemo(() => {
    if (!stage) return TRACE_STAGE
    const idx = STAGE_KEYS.indexOf(stage as StageKey)
    if (idx < 0) return TRACE_STAGE
    return idx < STAGE_KEYS.length - 1 ? STAGE_KEYS[idx + 1] : TRACE_STAGE
  }, [stage])

  const nextLabel = nextStage === TRACE_STAGE ? '追溯' : STAGE_LABELS[nextStage as StageKey]

  /** 把 ASPICE 工作副本落盘（不提示、不刷新），供手动保存与阶段版本保存复用 */
  const persistAspice = async () => {
    const s = useAspiceStore.getState()
    if (!s.projectId || !s.aspice) return
    const swe3 = s.aspice.swe3
    await Promise.all([
      saveAspiceProject(s.projectId, s.aspice),
      swe3 ? saveSwe3(s.projectId, {
        project_code: s.aspice.project_code,
        overview: swe3.overview,
        terms: swe3.terms,
        composition: swe3.composition,
        modules: swe3.modules,
        performance: swe3.performance,
        function_evaluation: swe3.function_evaluation,
        common_defs: swe3.common_defs,
        integration: swe3.integration,
        current_step: swe3.current_step,
      }) : Promise.resolve(),
    ])
    useAspiceStore.getState().markClean()
  }

  const saveAspice = async () => {
    const s = useAspiceStore.getState()
    if (!s.projectId || !s.aspice) return
    setSavingAspice(true)
    try {
      await persistAspice()
      message.success('已保存')
      void refresh()
    } catch (e) {
      message.error(errorDetail(e, '保存失败'))
    } finally {
      setSavingAspice(false)
    }
  }

  /** 阶段版本保存前：ASPICE 阶段先把当前编辑内容写入工作副本 */
  const beforeStageVersionSave = async () => {
    if (!isAspiceStage) return
    setSavingAspice(true)
    try {
      await persistAspice()
    } finally {
      setSavingAspice(false)
    }
  }

  /** 激活阶段版本后：把新的工作副本同步到页面/会话 */
  const handleStageVersionActivated = async (versionName: string) => {
    if (!projectId) return
    if (isAspiceStage) {
      setAspiceReloadToken((n) => n + 1)
      await refresh()
      return
    }
    if (stage === 'swe6') {
      try {
        const res = await loadCasesFromProject(projectId, versionName, true)
        const cases = await getCases()
        const s = useStore.getState()
        s.setTestCases(cases.data)
        s.setSourceFileName(`项目用例 ${res.data.version}`)
        s.setProject(projectId, summary?.name || projectId, res.data.version)
        setActiveVersion(res.data.version || versionName)
      } catch (e) {
        message.error(errorDetail(e, '加载生效版本用例失败'))
      }
    }
    await refresh()
  }

  const handleStageVersionChanged = async () => {
    await refresh()
  }

  const handleBind = async (root: string) => {
    if (!projectId) return
    setBinding(true)
    try {
      const fn = stage === 'swe4' ? bindUnitRoot : bindIntegrationRoot
      await fn(projectId, root.trim())
      message.success(root.trim() ? '已绑定测试目录' : '已解绑测试目录')
      await refresh()
    } catch (e) {
      message.error(errorDetail(e, '绑定失败'))
    } finally {
      setBinding(false)
    }
  }

  const openSettings = async () => {
    if (!summary) return
    try {
      const res = await getProjectScope(projectId)
      const enabled = STAGE_KEYS.filter((s) => res.data.scope?.[s]?.enabled !== false)
      setScopeEnabled(enabled)
      setTracePolicy(res.data.trace_policy || 'loose')
    } catch {
      const enabled = STAGE_KEYS.filter((s) => summary.scope?.[s]?.enabled !== false)
      setScopeEnabled(enabled)
      setTracePolicy(summary.trace_policy || 'loose')
    }
    setSettingsOpen(true)
  }

  const saveSettings = async () => {
    if (scopeEnabled.length === 0) {
      message.warning('至少启用一个阶段')
      return
    }
    setSavingSettings(true)
    try {
      await updateProjectScope(projectId, {
        scope: buildScope(scopeEnabled, summary?.scope),
        trace_policy: tracePolicy,
      })
      setSettingsOpen(false)
      message.success('已保存项目设置')
      await refresh()
    } catch (e) {
      message.error(errorDetail(e, '保存设置失败'))
    } finally {
      setSavingSettings(false)
    }
  }

  const handleSaveVersion = async () => {
    if (!projectId) return
    setSavingVersion(true)
    try {
      const res = await saveCasesToProject(projectId, newVersion.trim())
      message.success(`已保存到项目：${res.data.version}（${res.data.case_count} 条用例）`)
      setNewVersion('')
      const s = useStore.getState()
      s.setProject(projectId, summary?.name || projectId, res.data.version)
      await refresh()
      setStageVersionKey((k) => k + 1)
    } catch (e) {
      message.error(errorDetail(e, '保存到项目失败'))
    } finally {
      setSavingVersion(false)
    }
  }

  const handleUploadToProject = async (file: File) => {
    if (!projectId) return
    setUploadingExcel(true)
    try {
      const res = await uploadProjectExcel(file, projectId, newVersion.trim())
      message.success(`已上传 ${res.data.case_count} 条用例`)
      setNewVersion('')
      await refresh()
      setStageVersionKey((k) => k + 1)
    } catch (e) {
      message.error(errorDetail(e, '上传失败'))
    } finally {
      setUploadingExcel(false)
    }
  }

  const handleDeleteVersion = (version: string) => {
    if (!projectId) return
    Modal.confirm({
      title: `删除用例版本 ${version}？`,
      content: '删除后不可恢复',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await deleteProjectCaseVersion(projectId, version)
          message.success(`已删除版本 ${version}`)
          await refresh()
          setStageVersionKey((k) => k + 1)
        } catch (e) {
          message.error(errorDetail(e, '删除版本失败'))
        }
      },
    })
  }

  if (loading && !summary) {
    return (
      <div style={{ padding: 48, textAlign: 'center' }}>
        <Spin tip="加载项目…" />
      </div>
    )
  }

  if (loadError || !summary) {
    return (
      <div style={{ padding: 24 }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/projects')} style={{ marginBottom: 12 }}>
          返回项目列表
        </Button>
        <Alert type="error" showIcon message={loadError || '项目不存在'} />
      </div>
    )
  }

  const warnings = [...(stageStat?.warnings || []), ...(stageStat?.gate_messages || [])]
    .filter((w) => !dismissedWarnings.includes(w))
  const cov = summary.coverage || {}
  const uncoveredReqs = Math.max(
    0,
    Number(cov.requirements_total || 0) - Number(cov.requirements_with_sw_test || 0),
  )

  const stageLabel = stage === TRACE_STAGE
    ? '追溯'
    : (stage && STAGE_LABELS[stage as StageKey]) || stage || ''

  // 步骤图标/状态严格跟随阶段实际状态，避免 antd Steps 用 current 把前序步骤
  // 一律染成蓝色「已完成」、把当前步骤染成蓝色「进行中」：
  // 完成=绿勾，进行中=橙钟（不再用默认蓝色高亮），未开始/未启用=灰，受阻=红叉
  const stepStatusOf = (status?: string): 'finish' | 'process' | 'error' | 'wait' => {
    if (status === 'ready') return 'finish'
    if (status === 'partial') return 'process'
    if (status === 'blocked') return 'error'
    return 'wait'
  }
  const stepIconOf = (status?: string, color?: string) => {
    const style = { color }
    if (status === 'ready') return <CheckCircleFilled style={style} />
    if (status === 'partial') return <ClockCircleFilled style={style} />
    if (status === 'blocked') return <CloseCircleFilled style={style} />
    if (status === 'disabled') return <MinusCircleOutlined style={style} />
    return <ClockCircleFilled style={style} />
  }

  const stepItems = [
    ...STAGE_KEYS.map((key) => {
      const st = summary.stages?.[key]
      const m = stageStatusMeta(st?.status)
      const text = stageStatText(key, st)
      return {
        status: stepStatusOf(st?.status),
        icon: stepIconOf(st?.status, m.color),
        title: (
          <span style={{ color: m.color, fontWeight: key === stage ? 600 : 400 }}>
            {STAGE_LABELS[key]}
          </span>
        ),
        description: (
          <span style={{ fontSize: 12, color: m.color }}>
            {st?.status === 'disabled' ? '未启用' : `${m.label}${text ? ` · ${text}` : ''}`}
          </span>
        ),
      }
    }),
    {
      title: <span style={{ color: stage === TRACE_STAGE ? '#1677ff' : undefined, fontWeight: stage === TRACE_STAGE ? 600 : 400 }}>追溯</span>,
      description: <span style={{ fontSize: 12 }}>覆盖矩阵 · 桑基图</span>,
    },
  ]

  const exportItems: Array<{ stage: string; label: string; desc: string }> = [
    { stage: 'swe1', label: 'SWE.1 需求文档', desc: '在 SWE.1 阶段页导出需求规格 docx' },
    { stage: 'swe2', label: 'SWE.2 架构文档', desc: '在 SWE.2 阶段页导出架构设计 docx' },
    { stage: 'swe3', label: 'SWE.3 详细设计文档', desc: '在 SWE.3 阶段页导出详细设计 docx' },
    { stage: 'swe6', label: 'SWE.6 测试报告', desc: '前往执行工作台执行后在测试报告页导出' },
    { stage: 'trace', label: '追溯矩阵 SVG', desc: '在追溯页导出覆盖矩阵图表' },
  ]

  const renderAspiceStage = () => {
    if (aspiceLoading || !aspiceStore.aspice) {
      return (
        <div style={{ padding: 48, textAlign: 'center' }}>
          <Spin tip="加载 ASPICE 数据…" />
        </div>
      )
    }
    return (
      <>
        <Card size="small" style={{ marginBottom: 12 }}>
          <Space wrap>
            <Tag color={meta.color}>{meta.label}</Tag>
            <Text type="secondary">{stageStatText(stage, stageStat)}</Text>
            <Tooltip title={aspiceStore.isDirty ? '' : '没有未保存的修改'}>
              <Button
                type="primary"
                icon={<SaveOutlined />}
                loading={savingAspice}
                disabled={!aspiceStore.isDirty}
                onClick={() => void saveAspice()}
              >
                保存
              </Button>
            </Tooltip>
            {aspiceStore.isDirty ? <Text type="warning">有未保存修改</Text> : null}
            <Button onClick={() => goStage(nextStage)}>下一步：{nextLabel}</Button>
          </Space>
        </Card>
        <StageVersionBar
          projectId={projectId}
          stage={stage as StageVersionStage}
          refreshKey={stageVersionKey}
          disabled={savingAspice}
          beforeSave={beforeStageVersionSave}
          onActivated={handleStageVersionActivated}
          onSaved={handleStageVersionChanged}
          onDeleted={handleStageVersionChanged}
        />
        {stage === 'swe1' && <Swe1Step />}
        {stage === 'swe2' && <Swe2Step />}
        {stage === 'swe3' && <Swe3Step />}
      </>
    )
  }

  const renderBindingStage = () => {
    const isUnit = stage === 'swe4'
    const label = isUnit ? '单元测试目录' : '集成测试目录'
    const workbenchPath = `/workbench/${isUnit ? 'unit' : 'integration'}?projectId=${encodeURIComponent(projectId)}`
    return (
      <>
        <Card size="small" style={{ marginBottom: 12 }}>
          <Space wrap>
            <Tag color={meta.color}>{meta.label}</Tag>
            <Input
              style={{ width: 420 }}
              placeholder={`${label}绝对路径`}
              value={bindInput}
              onChange={(e) => setBindInput(e.target.value)}
              onPressEnter={() => void handleBind(bindInput)}
            />
            <Button
              type="primary"
              icon={<FolderOpenOutlined />}
              loading={binding}
              disabled={!bindInput.trim() || bindInput.trim() === boundRoot}
              onClick={() => void handleBind(bindInput)}
            >
              绑定目录
            </Button>
            {boundRoot ? (
              <Button danger loading={binding} onClick={() => void handleBind('')}>
                解绑
              </Button>
            ) : null}
            <Tooltip title={!boundRoot ? '请先绑定测试目录' : ''}>
              <span>
                <Button
                  type="primary"
                  icon={<PlayCircleOutlined />}
                  disabled={!boundRoot}
                  onClick={() => navigate(workbenchPath)}
                >
                  去执行
                </Button>
              </span>
            </Tooltip>
            <Button onClick={() => goStage(nextStage)}>下一步：{nextLabel}</Button>
          </Space>
          <div style={{ marginTop: 8 }}>
            {boundRoot ? (
              <Text type="secondary">当前绑定：{boundRoot}</Text>
            ) : (
              <Text type="secondary">未绑定：绑定后可在执行工作台运行该目录下的用例</Text>
            )}
          </div>
        </Card>

        <StageVersionBar
          projectId={projectId}
          stage={stage as StageVersionStage}
          refreshKey={stageVersionKey}
          disabled={binding}
          onActivated={handleStageVersionActivated}
          onSaved={handleStageVersionChanged}
          onDeleted={handleStageVersionChanged}
        />

        <Card size="small" title={isUnit ? '单元测试用例概览（只读）' : '集成测试用例概览（只读）'}>
          {!boundRoot ? (
            <Empty description={`尚未绑定${label}，请在上方输入目录并绑定`} />
          ) : scanLoading ? (
            <div style={{ padding: 24, textAlign: 'center' }}>
              <Spin tip="扫描测试目录…" />
            </div>
          ) : scanError ? (
            <Alert type="error" showIcon message={scanError} />
          ) : scanInfo ? (
            <>
              <Row gutter={16}>
                <Col><Statistic title="用例数" value={scanInfo.caseCount} /></Col>
                <Col><Statistic title="已有运行产物" value={scanInfo.reportCount} /></Col>
                <Col><Statistic title="通过" value={scanInfo.passed} /></Col>
                <Col><Statistic title="失败" value={scanInfo.failed} /></Col>
              </Row>
              <div style={{ marginTop: 12 }}>
                <Text type="secondary">
                  本阶段只负责目录绑定与只读概览；运行、清除与日志查看请点击「去执行」前往执行工作台。
                </Text>
              </div>
            </>
          ) : null}
        </Card>
      </>
    )
  }

  const renderSwe6 = () => {
    const executePath = `/workbench/execute?projectId=${encodeURIComponent(projectId)}${activeVersion ? `&version=${encodeURIComponent(activeVersion)}` : ''}`
    return (
      <>
        <Card size="small" style={{ marginBottom: 12 }}>
          <Space wrap>
            <Tag color={meta.color}>{meta.label}</Tag>
            <Text type="secondary">{stageStatText('swe6', stageStat)}</Text>
            <Button
              type="primary"
              icon={<PlayCircleOutlined />}
              onClick={() => navigate(executePath)}
            >
              去执行
            </Button>
            <Button onClick={() => goStage(TRACE_STAGE)}>查看追溯</Button>
            <Button icon={<ReloadOutlined />} onClick={() => void refresh()}>刷新</Button>
          </Space>
        </Card>

        <StageVersionBar
          projectId={projectId}
          stage="swe6"
          refreshKey={stageVersionKey}
          onActivated={handleStageVersionActivated}
          onSaved={handleStageVersionChanged}
          onDeleted={handleStageVersionChanged}
        />

        <Card size="small" title="用例版本管理" style={{ marginBottom: 12 }}>
          <Space direction="vertical" size={8} style={{ width: '100%' }}>
            <Space wrap align="center">
              <Text strong>版本列表：</Text>
              {versions.length === 0 ? (
                <Text type="secondary">暂无用例版本，可在下方生成/上传用例后保存到项目</Text>
              ) : versions.map((v) => (
                <Tag
                  key={v}
                  color={v === activeVersion ? 'green' : 'default'}
                  closable={v !== activeVersion}
                  onClose={(e) => {
                    e.preventDefault()
                    handleDeleteVersion(v)
                  }}
                >
                  {v}{v === activeVersion ? '（生效）' : ''}
                </Tag>
              ))}
            </Space>
            <Space wrap>
              <Input
                size="small"
                style={{ width: 170 }}
                placeholder="版本号（空=自动 vN）"
                value={newVersion}
                onChange={(e) => setNewVersion(e.target.value)}
              />
              <Tooltip title={testCaseCount === 0 ? '当前会话没有用例，请先在下方生成或上传' : ''}>
                <span>
                  <Button
                    size="small"
                    type="primary"
                    icon={<SaveOutlined />}
                    loading={savingVersion}
                    disabled={testCaseCount === 0}
                    onClick={() => void handleSaveVersion()}
                  >
                    保存当前用例到项目
                  </Button>
                </span>
              </Tooltip>
              <Upload
                accept=".xlsx,.xls"
                showUploadList={false}
                beforeUpload={(file) => {
                  void handleUploadToProject(file)
                  return false
                }}
              >
                <Button size="small" icon={<UploadOutlined />} loading={uploadingExcel}>
                  上传 Excel 到项目
                </Button>
              </Upload>
              <Button size="small" icon={<ReloadOutlined />} onClick={() => void refresh()}>
                刷新版本
              </Button>
            </Space>
            <Text type="secondary" style={{ fontSize: 12 }}>
              提示：生成/编辑用例后点击「保存当前用例到项目」或上传 Excel 创建版本；
              执行工作台会按所选版本加载用例，执行记录自动归属本项目。
            </Text>
          </Space>
        </Card>

        <Card
          size="small"
          title="最近执行结果"
          style={{ marginBottom: 12 }}
          extra={(
            <Button
              type="link"
              size="small"
              onClick={() => navigate(`/records/runs?projectId=${encodeURIComponent(projectId)}`)}
            >
              查看全部 →
            </Button>
          )}
        >
          {recentRunsLoading ? (
            <Spin size="small" />
          ) : recentRuns.length === 0 ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无该项目的执行记录" />
          ) : (
            <Table
              size="small"
              rowKey="run_id"
              pagination={false}
              dataSource={recentRuns}
              onRow={(record) => ({
                onClick: () => navigate(`/records/runs/${record.run_id}`),
                style: { cursor: 'pointer' },
              })}
              columns={[
                {
                  title: '执行时间',
                  dataIndex: 'started_at',
                  render: (t: string) => (t ? new Date(t).toLocaleString('zh-CN') : '-'),
                },
                {
                  title: '用例版本',
                  dataIndex: 'case_version',
                  render: (v?: string) => v || '-',
                },
                {
                  title: '通过率',
                  dataIndex: 'pass_rate',
                  render: (v: number) => `${Number(v ?? 0).toFixed(1)}%`,
                },
                {
                  title: '状态',
                  dataIndex: 'status',
                  render: (s: string) => (
                    <Tag color={runStatusColor(s)}>{runStatusLabel(s)}</Tag>
                  ),
                },
              ]}
            />
          )}
        </Card>

        <CaseGenPage />
      </>
    )
  }

  return (
    <div style={{ padding: 16 }}>
      {/* 面包屑：项目 / 项目名 / 阶段名 */}
      <Breadcrumb
        style={{ marginBottom: 8 }}
        items={[
          {
            title: (
              <a onClick={() => navigate('/projects')}>项目</a>
            ),
          },
          {
            title: (
              <a onClick={() => navigate(`/projects/${projectId}${stage ? `/${stage}` : ''}`)}>
                {summary.name}
              </a>
            ),
          },
          { title: stageLabel || '阶段' },
        ]}
      />

      {/* 页头 */}
      <Space wrap align="center" style={{ marginBottom: 12 }}>
        <Title level={4} style={{ margin: 0 }}>{summary.name}</Title>
        {summary.project_code ? <Tag>{summary.project_code}</Tag> : null}
        {summary.platform ? <Tag color="blue">平台: {summary.platform}</Tag> : null}
        <Tag color={summary.trace_policy === 'strict' ? 'red' : 'default'}>
          {summary.trace_policy === 'strict' ? '严格追溯' : '宽松追溯'}
        </Tag>
        <Select
          size="small"
          showSearch
          style={{ width: 190 }}
          placeholder="切换项目"
          value={projectId}
          optionFilterProp="label"
          options={allProjects.map((p) => ({
            value: p.project_id,
            label: p.project_code ? `${p.name} (${p.project_code})` : p.name,
          }))}
          onChange={handleSwitchProject}
        />
        <Button icon={<SettingOutlined />} onClick={() => void openSettings()}>项目设置</Button>
        <Button icon={<ExportOutlined />} onClick={() => setExportOpen(true)}>导出</Button>
        <Button icon={<ReloadOutlined />} onClick={() => void refresh()}>刷新</Button>
      </Space>

      {/* 六阶段 stepper */}
      <Card size="small" style={{ marginBottom: 12 }}>
        <Steps
          size="small"
          current={stage ? ALL_STAGES.indexOf(stage) : -1}
          onChange={(idx) => {
            const target = ALL_STAGES[idx]
            if (target) goStage(target)
          }}
          items={stepItems}
          style={{ overflowX: 'auto' }}
        />
      </Card>

      {/* 阶段概览 */}
      <Card size="small" style={{ marginBottom: 12 }}>
        <Row gutter={16}>
          <Col><Statistic title="需求总数" value={Number(cov.requirements_total || 0)} /></Col>
          <Col><Statistic title="需求测试覆盖率" value={Number(cov.req_coverage_rate ?? 0) * 100} precision={1} suffix="%" /></Col>
          <Col><Statistic title="未覆盖需求" value={uncoveredReqs} /></Col>
          <Col><Statistic title="用例已关联" value={Number(cov.sw_cases_linked || 0)} suffix={`/ ${Number(cov.sw_cases_total || 0)}`} /></Col>
          <Col><Statistic title="最近执行" value={summary.last_run_at || '—'} /></Col>
        </Row>
      </Card>

      {/* 上游缺失 / 门禁提示（黄色可关闭，不阻断） */}
      {warnings.length > 0 ? (
        <Alert
          type="warning"
          showIcon
          closable
          style={{ marginBottom: 12 }}
          message={summary.trace_policy === 'strict' ? '严格追溯提示' : '上游阶段提示'}
          description={(
            <Space direction="vertical" size={2}>
              {warnings.map((w) => (
                <span key={w}>{w}</span>
              ))}
            </Space>
          )}
          onClose={() => setDismissedWarnings((prev) => [...prev, ...warnings])}
        />
      ) : null}

      {/* 当前阶段内容 */}
      {!isValidStage ? (
        <div style={{ padding: 48, textAlign: 'center' }}><Spin /></div>
      ) : stage === TRACE_STAGE ? (
        <ProjectTracePage
          projectId={projectId}
          onNavigateStage={(s) => goStage(s)}
        />
      ) : isAspiceStage ? (
        renderAspiceStage()
      ) : stage === 'swe4' || stage === 'swe5' ? (
        renderBindingStage()
      ) : stage === 'swe6' ? (
        renderSwe6()
      ) : null}

      {/* 项目设置弹窗 */}
      <Modal
        title="项目设置"
        open={settingsOpen}
        onCancel={() => setSettingsOpen(false)}
        onOk={() => void saveSettings()}
        confirmLoading={savingSettings}
        okText="保存"
        cancelText="取消"
      >
        <Space direction="vertical" size="middle" style={{ width: '100%' }}>
          <div>
            <Text strong>启用的阶段</Text>
            <div style={{ marginTop: 8 }}>
              <Space size={4} wrap>
                {STAGE_KEYS.map((s) => (
                  <Checkbox
                    key={s}
                    checked={scopeEnabled.includes(s)}
                    onChange={(e) => {
                      setScopeEnabled((prev) => (
                        e.target.checked ? [...new Set([...prev, s])] : prev.filter((x) => x !== s)
                      ))
                    }}
                  >
                    {STAGE_LABELS[s]}
                  </Checkbox>
                ))}
              </Space>
            </div>
          </div>
          <div>
            <Text strong>追溯策略</Text>
            <div style={{ marginTop: 8 }}>
              <Radio.Group value={tracePolicy} onChange={(e) => setTracePolicy(e.target.value)}>
                <Space direction="vertical">
                  <Radio value="loose">宽松追溯（上游缺失仅提示，不阻断）</Radio>
                  <Radio value="strict">严格追溯（上游缺失阻断下游导出）</Radio>
                </Space>
              </Radio.Group>
            </div>
          </div>
        </Space>
      </Modal>

      {/* 导出弹窗 */}
      <Modal
        title={`导出物 - ${summary.name}`}
        open={exportOpen}
        onCancel={() => setExportOpen(false)}
        footer={null}
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          {exportItems.map((item) => (
            <Card key={item.stage} size="small">
              <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                <div>
                  <Text strong>{item.label}</Text>
                  <div><Text type="secondary" style={{ fontSize: 12 }}>{item.desc}</Text></div>
                </div>
                <Button
                  size="small"
                  onClick={() => {
                    setExportOpen(false)
                    goStage(item.stage)
                  }}
                >
                  前往
                </Button>
              </Space>
            </Card>
          ))}
        </Space>
      </Modal>
    </div>
  )
}
