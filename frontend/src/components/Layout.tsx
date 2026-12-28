import { useEffect, useMemo, useState } from 'react'
import { Layout as AntLayout, Menu, Badge, Tooltip } from 'antd'
import type { MenuProps } from 'antd'
import {
  ExperimentOutlined,
  FileTextOutlined,
  RobotOutlined,
  CloudUploadOutlined,
  FolderOpenOutlined,
  HistoryOutlined,
  BarChartOutlined,
  DeleteOutlined,
  PlusCircleOutlined,
  ApartmentOutlined,
  ClusterOutlined,
  InteractionOutlined,
  MergeCellsOutlined,
  CodeOutlined,
  FileAddOutlined,
  BookOutlined,
  PlayCircleOutlined,
  DesktopOutlined,
  FileDoneOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { useStore } from '../stores/useStore'
import { getSSHConfig } from '../api/axios'
import { STAGE_KEYS, STAGE_LABELS, type StageKey } from '../constants/stageStatus'
import {
  LAST_PROJECT_EVENT, getLastProject, getLastProjectName, getLastStage,
  getTabRoute, rememberTabRoute,
} from '../pages/projects/projectHelpers'

const { Sider, Content } = AntLayout

const HEADER_TABS = [
  { key: 'projects', label: '项目' },
  { key: 'workbench', label: '执行工作台' },
  { key: 'analysis', label: '代码分析' },
  { key: 'config', label: '配置' },
]

/** 「执行工作台」模块侧边菜单：按软件测试 / 单元测试 / 集成测试 分组 */
const WORKBENCH_SIDER_MENUS = [
  {
    key: 'group-swtest',
    type: 'group' as const,
    label: '软件测试',
    children: [
      { key: '/workbench/execute', icon: <ExperimentOutlined />, label: '软件测试执行' },
      { key: '/workbench/logs/board', icon: <DesktopOutlined />, label: '板端实时日志' },
      { key: '/logs', icon: <FileTextOutlined />, label: '执行日志' },
      { key: '/records/runs', icon: <HistoryOutlined />, label: '执行记录' },
      { key: '/records/reports', icon: <BarChartOutlined />, label: '测试报告' },
      { key: '/casegen/merge', icon: <MergeCellsOutlined />, label: '合并测试用例' },
    ],
  },
  {
    key: 'group-unit',
    type: 'group' as const,
    label: '单元测试',
    children: [
      { key: '/workbench/unit', icon: <CodeOutlined />, label: '单元测试执行' },
      { key: '/unittest/report', icon: <FileDoneOutlined />, label: '单元测试报告' },
      { key: '/casegen/unit', icon: <FileAddOutlined />, label: '单元测试用例' },
    ],
  },
  {
    key: 'group-integration',
    type: 'group' as const,
    label: '集成测试',
    children: [
      { key: '/workbench/integration', icon: <ApartmentOutlined />, label: '集成测试执行' },
      { key: '/integrationtest/report', icon: <FileDoneOutlined />, label: '集成测试报告' },
      { key: '/casegen/integration', icon: <FileAddOutlined />, label: '集成测试用例' },
    ],
  },
]

/** 「代码分析」模块侧边菜单（流程图 + 类图 + 时序图） */
const ANALYSIS_SIDER_MENUS = [
  { key: '/flowchart', icon: <ApartmentOutlined />, label: '函数流程图' },
  { key: '/classdiag/projects', icon: <ClusterOutlined />, label: '类图分析' },
  { key: '/seqdiag/projects', icon: <InteractionOutlined />, label: '函数时序图' },
]

/** 「配置」模块侧边菜单 */
const CONFIG_SIDER_MENUS = [
  { key: '/config/ai', icon: <RobotOutlined />, label: 'AI 配置方案' },
  { key: '/config/ai-prompts', icon: <FileTextOutlined />, label: '提示词配置' },
  { key: 'divider-env', type: 'divider' as const },
  { key: '/config/workspace', icon: <FolderOpenOutlined />, label: '工作区配置' },
  { key: '/config/cleanup', icon: <DeleteOutlined />, label: '文件清理' },
  { key: 'divider-tools', type: 'divider' as const },
  { key: '/tools/push', icon: <CloudUploadOutlined />, label: '文件推送' },
  { key: '/docs/manual', icon: <BookOutlined />, label: '说明书' },
]

export default function Layout({ children }: { children: React.ReactNode }) {
  const navigate = useNavigate()
  const location = useLocation()
  const sshStatus = useStore((state) => state.sshStatus)
  const sshConfig = useStore((state) => state.sshConfig)
  const isConnected = useStore((state) => state.isConnected)
  const isRunning = useStore((state) => state.isRunning)
  // 侧边栏收起状态持久化，刷新后沿用上次的展开/收起选择
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return localStorage.getItem('automatedTest.siderCollapsed') === '1'
    } catch {
      return false
    }
  })
  const toggleCollapsed = () => {
    setCollapsed((value) => {
      const next = !value
      try {
        localStorage.setItem('automatedTest.siderCollapsed', next ? '1' : '0')
      } catch {
        // 隐私模式 / 存储已满时忽略
      }
      return next
    })
  }
  const [lastProjectId, setLastProjectId] = useState(() => getLastProject() || '')
  const [lastProjectName, setLastProjectName] = useState(() => getLastProjectName() || '')

  const path = location.pathname

  // 同步最近项目上下文（ProjectWorkspacePage 挂载/切换项目时写入）
  useEffect(() => {
    const sync = () => {
      setLastProjectId(getLastProject() || '')
      setLastProjectName(getLastProjectName() || '')
    }
    sync()
    window.addEventListener(LAST_PROJECT_EVENT, sync)
    window.addEventListener('storage', sync)
    return () => {
      window.removeEventListener(LAST_PROJECT_EVENT, sync)
      window.removeEventListener('storage', sync)
    }
  }, [])

  // 根据路由自动判断当前激活的 Header Tab
  const activeTab = path.startsWith('/config') ||
    path.startsWith('/platforms') ||
    path.startsWith('/platform') ||
    path.startsWith('/tools') ||
    path.startsWith('/docs')
    ? 'config'
    : path.startsWith('/flowchart') ||
        path.startsWith('/classdiag') ||
        path.startsWith('/seqdiag')
      ? 'analysis'
      : path.startsWith('/projects') || path.startsWith('/aspice')
        ? 'projects'
        : 'workbench'

  // 记录每个 Tab 最后停留的路由（含 query），供切换 Tab 后恢复
  useEffect(() => {
    rememberTabRoute(activeTab, location.pathname + location.search)
  }, [activeTab, location.pathname, location.search])

  const projectMenus = useMemo<MenuProps['items']>(() => {
    const items: NonNullable<MenuProps['items']> = []
    if (lastProjectId) {
      items.push({
        key: 'group-current-project',
        type: 'group' as const,
        label: '项目阶段',
        children: [
          ...STAGE_KEYS.map((stage) => ({
            key: `/projects/${lastProjectId}/${stage}`,
            label: STAGE_LABELS[stage],
          })),
          { key: `/projects/${lastProjectId}/trace`, label: '追溯' },
        ],
      })
      items.push({ key: 'divider-project-list', type: 'divider' as const })
    }
    items.push(
      { key: '/projects', icon: <FolderOpenOutlined />, label: '项目列表' },
      { key: '/projects/new', icon: <PlusCircleOutlined />, label: '新建项目' },
    )
    return items
  }, [lastProjectId])

  const currentMenus = activeTab === 'projects'
    ? projectMenus
    : activeTab === 'analysis'
      ? ANALYSIS_SIDER_MENUS
      : activeTab === 'config'
        ? CONFIG_SIDER_MENUS
        : WORKBENCH_SIDER_MENUS

  useEffect(() => {
    if (useStore.getState().sshConfig) return
    getSSHConfig()
      .then((res) => useStore.getState().setSSHConfig(res.data))
      .catch(() => { /* 忽略，顶栏保持未配置提示 */ })
  }, [])

  const sshConfigured = Boolean(sshConfig?.host?.trim() || sshStatus?.connected)
  const sshStatusDot = sshConfigured ? 'success' as const : 'default' as const

  const selectedKey = (() => {
    // 单条用例详情页由用例表格进入，侧边栏保持高亮「软件测试执行」
    if (path.startsWith('/cases/')) return '/workbench/execute'
    if (path === '/' || path === '') return '/workbench/execute'
    if (path.startsWith('/workbench/execute')) return '/workbench/execute'
    if (path.startsWith('/workbench/unit')) return '/workbench/unit'
    if (path.startsWith('/workbench/integration')) return '/workbench/integration'
    if (path.startsWith('/workbench/logs/board') || path.startsWith('/logs/board')) return '/workbench/logs/board'
    if (path.startsWith('/platforms') || path.startsWith('/platform/profiles')) return '/config/workspace'
    if (path.startsWith('/projects/new')) return '/projects/new'
    if (path.startsWith('/projects/')) {
      const parts = path.split('/')
      const pid = parts[2] || ''
      const stage = parts[3] || ''
      const knownStage = stage === 'trace' || STAGE_KEYS.includes(stage as StageKey)
      if (pid && pid === lastProjectId && knownStage) return `/projects/${pid}/${stage}`
      return '/projects'
    }
    if (path.startsWith('/projects')) return '/projects'
    if (path.startsWith('/aspice/new')) return '/projects/new'
    if (path.startsWith('/aspice')) return '/projects'
    if (path === '/logs') return '/logs'
    if (path.startsWith('/config/workspace')) return '/config/workspace'
    if (path.startsWith('/config/ai-prompts')) return '/config/ai-prompts'
    if (path.startsWith('/config/ai')) return '/config/ai'
    if (path.startsWith('/config/cleanup')) return '/config/cleanup'
    if (path.startsWith('/docs/manual')) return '/docs/manual'
    if (path.startsWith('/tools/push')) return '/tools/push'
    if (path.startsWith('/records/reports')) return '/records/reports'
    if (path.startsWith('/records/runs') || path.startsWith('/records/compare')) return '/records/runs'
    if (path.startsWith('/unittest/report')) return '/unittest/report'
    if (path.startsWith('/integrationtest/report')) return '/integrationtest/report'
    if (path.startsWith('/casegen/unit')) return '/casegen/unit'
    if (path.startsWith('/casegen/integration')) return '/casegen/integration'
    if (path.startsWith('/unittest')) return '/workbench/unit'
    if (path.startsWith('/integrationtest')) return '/workbench/integration'
    if (path.startsWith('/casegen/merge')) return '/casegen/merge'
    if (path.startsWith('/casegen')) return '/workbench/execute'
    if (path.startsWith('/flowchart')) return '/flowchart'
    if (path.startsWith('/seqdiag')) return '/seqdiag/projects'
    if (path.startsWith('/classdiag')) return '/classdiag/projects'
    return '/workbench/execute'
  })()

  const handleTabClick = (key: string) => {
    if (key === activeTab) return
    if (key === 'projects') {
      const last = getLastProject()
      if (last) {
        const remembered = getTabRoute('projects')
        if (remembered && (remembered === `/projects/${last}` || remembered.startsWith(`/projects/${last}/`))) {
          navigate(remembered)
          return
        }
        const stage = getLastStage(last)
        navigate(`/projects/${last}${stage ? `/${stage}` : ''}`)
        return
      }
      navigate('/projects')
      return
    }
    if (key === 'workbench') {
      navigate(getTabRoute('workbench') || '/workbench/execute')
      return
    }
    if (key === 'analysis') {
      navigate(getTabRoute('analysis') || '/classdiag/projects')
      return
    }
    if (key === 'config') {
      const remembered = getTabRoute('config') || ''
      // 旧版本可能记住已移除的 /config/ssh（现重定向到执行页），
      // 直接跳转会看起来像配置页打不开，这里回落到 AI 配置方案。
      const target = remembered.startsWith('/config/') && remembered !== '/config/ssh'
        ? remembered
        : '/config/ai'
      navigate(target)
    }
  }

  const siderTitle = activeTab === 'projects'
    ? (lastProjectName || lastProjectId || '项目')
    : activeTab === 'analysis'
      ? '代码分析'
      : activeTab === 'config'
        ? '配置'
        : '执行工作台'

  // 项目模块侧栏标题显示项目名称，点击进入项目列表（可切换 / 新建项目）
  const handleSiderTitleClick = () => {
    if (activeTab === 'projects') navigate('/projects')
  }

  return (
    <AntLayout className="app-shell">
      {/* ===== 顶部 Header（白底 + 底部细线） ===== */}
      <div className="app-header">
        <div className="header-brand">
          <div className="header-brand-icon">
            <ExperimentOutlined />
          </div>
          <span className="header-brand-text">Camera管理</span>
        </div>
        <div className="header-nav">
          {HEADER_TABS.map((tab) => (
            <div
              key={tab.key}
              className={`header-nav-item ${activeTab === tab.key ? 'active' : ''}`}
              onClick={() => handleTabClick(tab.key)}
              style={{ cursor: 'pointer' }}
            >
              {tab.label}
            </div>
          ))}
        </div>
        <div className="header-right">
          {isRunning && (
            <Badge
              status="processing"
              text={
                <span
                  style={{ fontSize: 12, color: '#1677ff', cursor: 'pointer' }}
                  onClick={() => navigate('/workbench/execute')}
                >
                  <PlayCircleOutlined style={{ marginRight: 4 }} />
                  运行中
                </span>
              }
            />
          )}
          <Badge status={sshStatusDot} text={
            <span style={{ fontSize: 12, color: '#5e6c84' }}>
              {sshConfigured ? 'SSH 已配置' : 'SSH 未配置'}
            </span>
          } />
          <Badge status={isConnected ? 'success' : 'error'} text={
            <span style={{ fontSize: 12, color: '#5e6c84' }}>
              {isConnected ? 'WS 已连接' : 'WS 未连接'}
            </span>
          } />
        </div>
      </div>

      <AntLayout className="app-body">
        {/* ===== 左侧 Sider（白底 + 右侧细线） ===== */}
        <Sider
          collapsible
          trigger={null}
          collapsed={collapsed}
          onCollapse={setCollapsed}
          width={180}
          collapsedWidth={56}
          className={`app-sider ${collapsed ? 'sider-collapsed' : ''}`}
          theme="light"
        >
          <div className="sider-logo">
            <ExperimentOutlined className="logo-icon" />
            {activeTab === 'projects' ? (
              <Tooltip title={`${siderTitle}（点击进入项目列表，可切换或新建项目）`} placement="right">
                <span
                  className="logo-text sider-title-link"
                  role="button"
                  tabIndex={0}
                  onClick={handleSiderTitleClick}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      handleSiderTitleClick()
                    }
                  }}
                >
                  {siderTitle}
                </span>
              </Tooltip>
            ) : (
              <span className="logo-text">{siderTitle}</span>
            )}
            <Tooltip title={collapsed ? '展开菜单' : '收起菜单'} placement="right">
              <button
                type="button"
                className="sider-collapse-btn"
                aria-label={collapsed ? '展开菜单' : '收起菜单'}
                onClick={toggleCollapsed}
              >
                {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              </button>
            </Tooltip>
          </div>
          <Menu
            mode="inline"
            selectedKeys={[selectedKey]}
            items={currentMenus}
            onClick={({ key }) => {
              if (!key.startsWith('divider')) {
                navigate(key)
              }
            }}
          />
        </Sider>

        {/* ===== 内容区 ===== */}
        <Content className="page-content">
          {children}
        </Content>
      </AntLayout>
    </AntLayout>
  )
}
