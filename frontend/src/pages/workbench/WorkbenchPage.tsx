/**
 * 执行工作台（UI 修复方案 P1 1-1 / 1-2 / 1-3 / 1-4）。
 *
 * 跨项目的统一执行中心，三个子页面共用 ExecutionContextBar：
 *  - execute：SWE.6 软件测试执行（Dashboard）
 *  - unit：SWE.4 单元测试执行（UnitTestRunPage）
 *  - integration：SWE.5 集成测试执行（IntegrationTestRunPage）
 *
 * 项目 / 版本写入 localStorage（workbench.projectId / workbench.version）
 * 与 URL 查询参数，切换顶栏 Tab 后回来可恢复。
 */
import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Button, Card, Empty, Spin, message } from 'antd'
import Dashboard from '../Dashboard'
import UnitTestRunPage from '../unittest/UnitTestRunPage'
import IntegrationTestRunPage from '../integrationtest/IntegrationTestRunPage'
import ExecutionContextBar, { type WorkbenchMode } from '../../components/ExecutionContextBar'
import { getCases } from '../../api/axios'
import { getProjectStages, listProjectSummaries, type ProjectSummary } from '../../api/projectApi'
import { listProjectCaseVersions, loadCasesFromProject } from '../../api/testProjectApi'
import { useStore } from '../../stores/useStore'
import { getLastProject, rememberLastProject } from '../projects/projectHelpers'

const WB_PROJECT_KEY = 'workbench.projectId'
const WB_VERSION_KEY = 'workbench.version'
const DIR_KEYS: Record<string, string> = {
  unit: 'unitrun.testDirectory',
  integration: 'integrationrun.testDirectory',
}

function readLS(key: string): string {
  try {
    return localStorage.getItem(key) || ''
  } catch {
    return ''
  }
}

function writeLS(key: string, value: string) {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch {
    // ignore
  }
}

function errorDetail(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}

export default function WorkbenchPage({ mode }: { mode: WorkbenchMode }) {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [projectsLoading, setProjectsLoading] = useState(true)
  const [projectsOk, setProjectsOk] = useState(false)

  const [projectId, setProjectId] = useState<string>(() => (
    searchParams.get('projectId') || readLS(WB_PROJECT_KEY) || getLastProject() || ''
  ))
  const [version, setVersion] = useState<string>(() => (
    searchParams.get('version') || readLS(WB_VERSION_KEY) || ''
  ))

  const [versions, setVersions] = useState<string[]>([])
  const [activeVersion, setActiveVersion] = useState('')
  const [versionsLoaded, setVersionsLoaded] = useState(mode !== 'execute')

  const [sessionReady, setSessionReady] = useState(mode !== 'execute')
  const [sessionLoading, setSessionLoading] = useState(false)

  const [boundRoot, setBoundRoot] = useState('')
  const [boundLoaded, setBoundLoaded] = useState(mode === 'execute')

  // 加载项目列表
  useEffect(() => {
    let alive = true
    setProjectsLoading(true)
    listProjectSummaries()
      .then((res) => {
        if (!alive) return
        setProjects(res.data.projects || [])
        setProjectsOk(true)
      })
      .catch(() => {
        if (alive) setProjectsOk(false)
      })
      .finally(() => {
        if (alive) setProjectsLoading(false)
      })
    return () => { alive = false }
  }, [])

  // 项目列表加载成功后校验当前项目是否仍存在
  useEffect(() => {
    if (projectsLoading || !projectsOk) return
    if (projectId && !projects.some((p) => p.project_id === projectId)) {
      setProjectId('')
      writeLS(WB_PROJECT_KEY, '')
    }
  }, [projectsLoading, projectsOk, projects, projectId])

  // 记录工作台项目 & 最近项目上下文
  useEffect(() => {
    writeLS(WB_PROJECT_KEY, projectId)
    if (projectId) {
      const proj = projects.find((p) => p.project_id === projectId)
      rememberLastProject(projectId, proj?.name)
    }
  }, [projectId, projects])

  useEffect(() => {
    writeLS(WB_VERSION_KEY, version)
  }, [version])

  // URL 查询参数同步（便于刷新 / 复制链接直达）
  useEffect(() => {
    const next = new URLSearchParams(searchParams)
    let changed = false
    if (projectId) {
      if (next.get('projectId') !== projectId) {
        next.set('projectId', projectId)
        changed = true
      }
    } else if (next.has('projectId')) {
      next.delete('projectId')
      changed = true
    }
    if (mode === 'execute') {
      if (version) {
        if (next.get('version') !== version) {
          next.set('version', version)
          changed = true
        }
      } else if (next.has('version')) {
        next.delete('version')
        changed = true
      }
    }
    if (changed) setSearchParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, version, mode])

  // SWE.6：加载项目用例版本列表
  useEffect(() => {
    if (mode !== 'execute') {
      setVersionsLoaded(true)
      return
    }
    if (!projectId) {
      setVersions([])
      setActiveVersion('')
      setVersionsLoaded(true)
      return
    }
    let alive = true
    setVersionsLoaded(false)
    listProjectCaseVersions(projectId)
      .then((res) => {
        if (!alive) return
        const list = res.data.versions || []
        const act = res.data.active || list[0] || ''
        setVersions(list)
        setActiveVersion(act)
        setVersion((prev) => (prev && list.includes(prev) ? prev : act))
      })
      .catch(() => {
        if (alive) {
          setVersions([])
          setActiveVersion('')
        }
      })
      .finally(() => {
        if (alive) setVersionsLoaded(true)
      })
    return () => { alive = false }
  }, [mode, projectId])

  // SWE.6：把所选项目 / 版本的用例加载进当前会话
  useEffect(() => {
    if (mode !== 'execute') return
    if (!projectId) {
      if (useStore.getState().projectId) {
        useStore.getState().setProject('', '')
      }
      setSessionReady(true)
      return
    }
    if (!versionsLoaded) return
    const proj = projects.find((p) => p.project_id === projectId)
    const name = proj?.name || projectId
    const st = useStore.getState()
    if (st.projectId === projectId && (st.caseVersion || '') === (version || '')) {
      setSessionReady(true)
      return
    }
    let alive = true
    setSessionReady(false)
    setSessionLoading(true)
    ;(async () => {
      try {
        if (version) {
          const res = await loadCasesFromProject(projectId, version, true)
          const cases = await getCases()
          if (!alive) return
          const s = useStore.getState()
          s.setTestCases(cases.data)
          s.setSourceFileName(`项目用例 ${res.data.version}`)
          s.setProject(projectId, name, res.data.version)
        } else {
          useStore.getState().setProject(projectId, name, '')
        }
        if (alive) setSessionReady(true)
      } catch (e) {
        if (alive) {
          message.error(errorDetail(e, '加载项目用例失败'))
          setSessionReady(true)
        }
      } finally {
        if (alive) setSessionLoading(false)
      }
    })()
    return () => { alive = false }
  }, [mode, projectId, version, projects, versionsLoaded])

  // SWE.4/5：读取项目绑定的测试目录并写入本地存储，供执行页自动扫描
  useEffect(() => {
    if (mode === 'execute') {
      setBoundRoot('')
      setBoundLoaded(true)
      return
    }
    if (!projectId) {
      setBoundRoot('')
      setBoundLoaded(true)
      return
    }
    let alive = true
    setBoundLoaded(false)
    const stageKey = mode === 'unit' ? 'swe4' : 'swe5'
    getProjectStages(projectId)
      .then((res) => {
        if (!alive) return
        const root = String(res.data.stages?.[stageKey]?.stats?.test_root || '')
        setBoundRoot(root)
        if (root) writeLS(DIR_KEYS[mode], root)
      })
      .catch(() => {
        if (alive) setBoundRoot('')
      })
      .finally(() => {
        if (alive) setBoundLoaded(true)
      })
    return () => { alive = false }
  }, [mode, projectId])

  const handleProjectChange = (id: string) => {
    setProjectId(id)
    setVersion('')
    setSessionReady(mode !== 'execute')
    setBoundRoot('')
    setBoundLoaded(mode === 'execute')
  }

  const handleVersionChange = (v: string) => {
    setVersion(v)
    setSessionReady(false)
  }

  const selectedProject = projects.find((p) => p.project_id === projectId)
  const bindStage = mode === 'unit' ? 'swe4' : 'swe5'

  const renderBody = () => {
    if (mode === 'execute') {
      if (!sessionReady || sessionLoading) {
        return (
          <div style={{ padding: 48, textAlign: 'center' }}>
            <Spin tip="加载项目用例…" />
          </div>
        )
      }
      return (
        <Dashboard
          key={`wb-${projectId}-${version}`}
          skipProjectSync={!projectId}
          projects={projects}
          projectId={projectId}
          onProjectChange={handleProjectChange}
          versions={versions}
          activeVersion={activeVersion}
          version={version}
          onVersionChange={handleVersionChange}
          projectsLoading={projectsLoading}
        />
      )
    }
    if (!boundLoaded) {
      return (
        <div style={{ padding: 48, textAlign: 'center' }}>
          <Spin tip="加载项目测试目录…" />
        </div>
      )
    }
    if (projectId && !boundRoot) {
      return (
        <Card>
          <Empty description={`项目尚未绑定${mode === 'unit' ? '单元测试' : '集成测试'}目录`}>
            <Button type="primary" onClick={() => navigate(`/projects/${projectId}/${bindStage}`)}>
              去项目绑定
            </Button>
          </Empty>
        </Card>
      )
    }
    if (mode === 'unit') {
      return <UnitTestRunPage key={`unit-${projectId}-${boundRoot}`} />
    }
    return <IntegrationTestRunPage key={`int-${projectId}-${boundRoot}`} />
  }

  return (
    <div style={{ padding: 16 }}>
      {mode !== 'execute' && (
        <ExecutionContextBar
          mode={mode}
          projects={projects}
          projectId={projectId}
          projectName={selectedProject?.name}
          onProjectChange={handleProjectChange}
          versions={versions}
          activeVersion={activeVersion}
          version={version}
          onVersionChange={handleVersionChange}
          boundRoot={boundRoot}
          onNavigate={navigate}
          loading={projectsLoading}
        />
      )}
      {renderBody()}
    </div>
  )
}
