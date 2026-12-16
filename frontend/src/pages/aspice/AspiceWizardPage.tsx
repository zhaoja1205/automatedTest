/**
 * ASPICE 文档 — 向导页面。
 *
 * 用 Tabs 切 SWE.1 需求分析 / SWE.2 架构设计两个阶段。
 * 支持 /aspice/new（新建）和 /aspice/edit/:projectId（编辑）。
 */
import { useEffect, useState, useCallback, useRef } from 'react'
import { Tabs, Button, Space, message, Spin } from 'antd'
import { useParams, useNavigate } from 'react-router-dom'
import { createDefaultAspice, useAspiceStore } from '../../stores/useAspiceStore'
import {
  getAspiceProject,
  getAspiceProjectInfo,
  saveAspiceProject,
  createAspiceProject,
  listAspiceProjects,
  saveSwe3,
} from '../../api/aspiceApi'
import Swe1Step from '../../components/aspice/Swe1Step'
import Swe2Step from '../../components/aspice/Swe2Step'
import Swe3Step from '../../components/aspice/Swe3Step'

export default function AspiceWizardPage() {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const store = useAspiceStore()
  const [loading, setLoading] = useState(false)
  const creatingProjectRef = useRef(false)

  useEffect(() => {
    if (projectId) {
      loadProject(projectId)
    } else {
      store.reset()
      // 新建模式：自动创建项目
      ensureProject()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  const ensureProject = async () => {
    if (creatingProjectRef.current) return
    creatingProjectRef.current = true
    try {
      const name = `新建ASPICE项目_${new Date().toLocaleDateString('zh-CN')}`
      const reused = await findReusableProject(name)
      if (reused) {
        navigate(`/aspice/edit/${reused.project_id}`, { replace: true })
        return
      }
      const res = await createAspiceProject(name)
      store.setProject(res.data.project_id, res.data.name, createDefaultAspice())
      navigate(`/aspice/edit/${res.data.project_id}`, { replace: true })
    } catch {
      message.error('创建项目失败')
      navigate('/aspice/projects')
    } finally {
      creatingProjectRef.current = false
    }
  }

  /**
   * 复用今天自动建过、但从未编辑过的空项目。
   * 否则每进一次 /aspice/new 就会在项目列表里多留一条空项目。
   */
  const findReusableProject = async (name: string) => {
    try {
      const res = await listAspiceProjects()
      const candidates = (res.data || [])
        .filter((p) => p.name === name && p.created_at === p.updated_at)
        .sort((a, b) => (a.created_at < b.created_at ? 1 : -1))
      if (candidates.length === 0) return undefined
      const candidate = candidates[0]
      // created_at === updated_at 只说明没保存过，再确认一次内容确实为空
      const data = await getAspiceProject(candidate.project_id)
      const empty =
        !data.data.project_code &&
        (data.data.swe1?.requirements?.length ?? 0) === 0 &&
        (data.data.swe2?.components?.length ?? 0) === 0
      return empty ? candidate : undefined
    } catch {
      return undefined
    }
  }

  const loadProject = async (id: string) => {
    const current = useAspiceStore.getState()
    // 从「项目管理」返回同一项目时，优先保留前端未保存的解析/编辑结果，避免被后端旧数据覆盖。
    if (current.projectId === id && current.aspice) return

    setLoading(true)
    try {
      const [infoRes, aspiceRes] = await Promise.all([
        getAspiceProjectInfo(id),
        getAspiceProject(id),
      ])
      store.setProject(id, infoRes.data.name, {
        ...createDefaultAspice(),
        ...aspiceRes.data,
        swe1: { ...createDefaultAspice().swe1, ...aspiceRes.data.swe1 },
        swe2: { ...createDefaultAspice().swe2, ...aspiceRes.data.swe2 },
        swe3: { ...createDefaultAspice().swe3!, ...(aspiceRes.data.swe3 || {}) },
      })
    } catch {
      message.error('加载项目失败')
      navigate('/aspice/projects')
    } finally {
      setLoading(false)
    }
  }

  const saveCurrent = useCallback(async () => {
    if (!store.projectId || !store.aspice) return
    try {
      // 后端 PUT /aspice/projects/{id} 只接 project_code/swe1/swe2，
      // SWE.3 要走独立端点 /swe3；两段并行推。
      const swe3 = store.aspice.swe3
      await Promise.all([
        saveAspiceProject(store.projectId, store.aspice),
        swe3 ? saveSwe3(store.projectId, {
          project_code: store.aspice.project_code,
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
      store.markClean()
    } catch {
      message.error('保存失败')
    }
  }, [store])

  if (!store.aspice) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '60vh' }}>
        <Spin size="large" tip="初始化 ASPICE 项目..." />
      </div>
    )
  }

  if (loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '60vh' }}>
        <Spin size="large" tip="加载项目..." />
      </div>
    )
  }

  return (
    <div style={{ padding: 24 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <h2 style={{ margin: 0 }}>
          {store.projectName || 'ASPICE 文档'} — ID 链路：{store.aspice?.project_code || '未设代号'}_001 → -R001 → -A001
        </h2>
        <Space>
          <Button onClick={() => navigate('/aspice/projects')}>返回列表</Button>
          <Button onClick={saveCurrent} disabled={!store.isDirty}>保存</Button>
        </Space>
      </div>

      <Tabs
        activeKey={store.currentPhase}
        onChange={(key) => {
          if (store.isDirty) saveCurrent()
          store.setCurrentPhase(key as 'swe1' | 'swe2' | 'swe3')
        }}
        items={[
          {
            key: 'swe1',
            label: `SWE.1 需求分析 (${store.aspice?.swe1?.requirements?.length || 0})`,
            children: <Swe1Step />,
          },
          {
            key: 'swe2',
            label: `SWE.2 架构设计 (${store.aspice?.swe2?.mappings?.length || 0})`,
            children: <Swe2Step />,
          },
          {
            key: 'swe3',
            label: `SWE.3 详细设计 (${store.aspice?.swe3?.modules?.length || 0})`,
            children: <Swe3Step />,
          },
        ]}
      />
    </div>
  )
}
