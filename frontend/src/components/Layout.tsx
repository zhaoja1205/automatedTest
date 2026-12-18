import { useState } from 'react'
import { Layout as AntLayout, Menu, Badge, Tooltip } from 'antd'
import {
  ExperimentOutlined,
  FileTextOutlined,
  FileAddOutlined,
  RobotOutlined,
  CloudUploadOutlined,
  ApiOutlined,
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
  CodeSandboxOutlined,
  PlayCircleOutlined,
  FileDoneOutlined,
  SettingOutlined,
  BookOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
} from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { useStore } from '../stores/useStore'

const { Sider, Content } = AntLayout

const HEADER_TABS = [
  { key: 'swtest', label: '软件测试' },
  { key: 'unit', label: '单元测试' },
  { key: 'aspice', label: 'ASPICE 文档' },
  { key: 'analysis', label: '代码分析' },
  { key: 'ai', label: 'AI 配置' },
]

/**
 * 「软件测试」模块侧边菜单：
 * 测试执行 / 日志 + 记录报告 + 软件测试用例 + 用例合并 + 环境配置。
 */
const SWTEST_SIDER_MENUS = [
  { key: '/', icon: <ExperimentOutlined />, label: '测试执行' },
  { key: '/logs', icon: <FileTextOutlined />, label: '执行日志' },
  { key: '/logs/board', icon: <CodeOutlined />, label: '板端实时日志' },
  { key: 'divider-report', type: 'divider' as const },
  { key: '/records/runs', icon: <HistoryOutlined />, label: '执行记录' },
  { key: '/records/reports', icon: <BarChartOutlined />, label: '测试报告' },
  { key: 'divider-casegen', type: 'divider' as const },
  { key: '/casegen', icon: <FileAddOutlined />, label: '软件测试用例' },
  { key: '/casegen/merge', icon: <MergeCellsOutlined />, label: '合并测试用例' },
  { key: 'divider-config', type: 'divider' as const },
  { key: '/config/ssh', icon: <ApiOutlined />, label: 'SSH 连接' },
  { key: '/config/workspace', icon: <FolderOpenOutlined />, label: '工作区配置' },
  { key: '/config/cleanup', icon: <DeleteOutlined />, label: '文件清理' },
  { key: 'divider-tools', type: 'divider' as const },
  { key: '/tools/push', icon: <CloudUploadOutlined />, label: '文件推送' },
  { key: '/docs/manual', icon: <BookOutlined />, label: '说明书' },
]

/** 「单元测试」模块侧边菜单：单元测试 + 集成测试 的用例生成 / 执行 / 报告 */
const UNIT_SIDER_MENUS = [
  { key: '/casegen/unit', icon: <CodeSandboxOutlined />, label: '单元测试用例' },
  { key: '/unittest/run', icon: <PlayCircleOutlined />, label: '单元测试执行' },
  { key: '/unittest/report', icon: <FileDoneOutlined />, label: '单元测试报告' },
  { key: 'divider-integration', type: 'divider' as const },
  { key: '/casegen/integration', icon: <ApartmentOutlined />, label: '集成测试用例' },
  { key: '/integrationtest/run', icon: <PlayCircleOutlined />, label: '集成测试执行' },
  { key: '/integrationtest/report', icon: <FileDoneOutlined />, label: '集成测试报告' },
  { key: 'divider-unit-config', type: 'divider' as const },
  { key: '/unittest/config', icon: <SettingOutlined />, label: '单元测试配置' },
]

/** 「ASPICE 文档」模块侧边菜单 */
const ASPICE_SIDER_MENUS = [
  { key: '/aspice/projects', icon: <FolderOpenOutlined />, label: '项目管理' },
  { key: '/aspice/new', icon: <PlusCircleOutlined />, label: '新建项目' },
]

/** 「代码分析」模块侧边菜单（流程图 + 类图 + 时序图） */
const ANALYSIS_SIDER_MENUS = [
  { key: '/flowchart', icon: <ApartmentOutlined />, label: '函数流程图' },
  { key: '/classdiag/projects', icon: <ClusterOutlined />, label: '类图分析' },
  { key: '/seqdiag/projects', icon: <InteractionOutlined />, label: '函数时序图' },
]

/** 「AI 配置」模块侧边菜单 */
const AI_SIDER_MENUS = [
  { key: '/config/ai', icon: <RobotOutlined />, label: 'AI 配置方案' },
  { key: '/config/ai-prompts', icon: <FileTextOutlined />, label: '提示词配置' },
]

export default function Layout({ children }: { children: React.ReactNode }) {
  const navigate = useNavigate()
  const location = useLocation()
  const sshStatus = useStore((state) => state.sshStatus)
  const isConnected = useStore((state) => state.isConnected)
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

  // 根据路由自动判断当前激活的 Header Tab
  const activeTab = location.pathname.startsWith('/config/ai')
    ? 'ai'
    : location.pathname.startsWith('/casegen/unit') ||
        location.pathname.startsWith('/casegen/integration') ||
        location.pathname.startsWith('/integrationtest') ||
        location.pathname.startsWith('/unittest')
      ? 'unit'
      : location.pathname.startsWith('/casegen')
        ? 'swtest'
        : location.pathname.startsWith('/aspice')
          ? 'aspice'
          : location.pathname.startsWith('/flowchart') ||
              location.pathname.startsWith('/classdiag') ||
              location.pathname.startsWith('/seqdiag')
            ? 'analysis'
            : 'swtest'

  // 根据 Tab 切换侧边菜单（记录报告页面已并入「软件测试」模块）
  const currentMenus = activeTab === 'unit'
    ? UNIT_SIDER_MENUS
    : activeTab === 'aspice'
      ? ASPICE_SIDER_MENUS
      : activeTab === 'analysis'
        ? ANALYSIS_SIDER_MENUS
        : activeTab === 'ai'
          ? AI_SIDER_MENUS
          : SWTEST_SIDER_MENUS

  const sshStatusDot = sshStatus?.connected
    ? 'success' as const
    : sshStatus?.tested
      ? 'error' as const
      : 'default' as const

  const selectedKey = (() => {
    const path = location.pathname
    if (path === '/' || path === '') return '/'
    // 单条用例详情页由用例表格进入，侧边栏保持高亮「测试执行」
    if (path.startsWith('/cases/')) return '/'
    if (path === '/logs') return '/logs'
    if (path.startsWith('/logs/board')) return '/logs/board'
    if (path.startsWith('/config/ssh')) return '/config/ssh'
    if (path.startsWith('/config/workspace')) return '/config/workspace'
    if (path.startsWith('/config/ai-prompts')) return '/config/ai-prompts'
    if (path.startsWith('/config/ai')) return '/config/ai'
    if (path.startsWith('/config/cleanup')) return '/config/cleanup'
    if (path.startsWith('/docs/manual')) return '/docs/manual'
    if (path.startsWith('/tools/push')) return '/tools/push'
    // 记录报告模块
    if (path.startsWith('/records/reports')) return '/records/reports'
    if (path.startsWith('/records/runs') || path.startsWith('/records/compare')) return '/records/runs'
    // 单元测试模块
    if (path.startsWith('/unittest/report')) return '/unittest/report'
    if (path.startsWith('/unittest/config')) return '/unittest/config'
    if (path.startsWith('/unittest/run')) return '/unittest/run'
    if (path.startsWith('/casegen/unit')) return '/casegen/unit'
    // 集成测试模块
    if (path.startsWith('/integrationtest/report')) return '/integrationtest/report'
    if (path.startsWith('/integrationtest/run')) return '/integrationtest/run'
    if (path.startsWith('/casegen/integration')) return '/casegen/integration'
    // 软件测试模块（用例生成）
    if (path.startsWith('/casegen/merge')) return '/casegen/merge'
    if (path.startsWith('/casegen')) return '/casegen'
    // ASPICE 文档模块
    if (path.startsWith('/aspice/new') || path.startsWith('/aspice/edit')) return '/aspice/new'
    if (path.startsWith('/aspice/projects')) return '/aspice/projects'
    // 函数流程图模块
    if (path.startsWith('/flowchart')) return '/flowchart'
    // 时序图模块
    if (path.startsWith('/seqdiag')) return '/seqdiag/projects'
    // 类图分析模块
    if (path.startsWith('/classdiag')) return '/classdiag/projects'
    return '/'
  })()

  const handleTabClick = (key: string) => {
    if (key === 'swtest') navigate('/')
    else if (key === 'unit') navigate('/casegen/unit')
    else if (key === 'aspice') navigate('/aspice/projects')
    else if (key === 'analysis') navigate('/classdiag/projects')
    else if (key === 'ai') navigate('/config/ai')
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
          {HEADER_TABS.map(tab => (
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
          <Badge status={sshStatusDot} text={
            <span style={{ fontSize: 12, color: '#5e6c84' }}>
              {sshStatus?.connected ? 'SSH 已连接' : 'SSH 未连接'}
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
            <span className="logo-text">
              {activeTab === 'unit' ? '单元测试' : activeTab === 'aspice' ? 'ASPICE 导航' : activeTab === 'analysis' ? '代码分析' : activeTab === 'ai' ? 'AI 配置' : activeTab === 'swtest' ? '软件测试' : '功能导航'}
            </span>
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
              if (!key.startsWith('divider')) navigate(key)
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
