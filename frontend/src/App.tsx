import { BrowserRouter, Routes, Route, Navigate, useParams, useSearchParams } from 'react-router-dom'
import Layout from './components/Layout'
import CaseDetailPage from './pages/CaseDetailPage'
import IntegrationTestReportPage from './pages/integrationtest/IntegrationTestReportPage'
import UnitTestReportPage from './pages/unittest/UnitTestReportPage'
import UnitTestGenPage from './pages/casegen/UnitTestGenPage'
import IntegrationTestGenPage from './pages/casegen/IntegrationTestGenPage'
import LogViewer from './pages/LogViewer'
import BoardLogPage from './pages/BoardLogPage'
import WorkspaceConfigPage from './pages/WorkspaceConfigPage'
import AIConfigPage from './pages/AIConfigPage'
import PromptConfigPage from './pages/PromptConfigPage'
import CleanupConfigPage from './pages/CleanupConfigPage'
import FilePushPage from './pages/FilePushPage'
import ManualPage from './pages/ManualPage'
import ExecutionHistoryPage from './pages/ExecutionHistoryPage'
import RunDetailPage from './pages/RunDetailPage'
import RunComparePage from './pages/RunComparePage'
import ReportsPage from './pages/ReportsPage'
import ReportViewPage from './pages/ReportViewPage'
import MergeCasesPage from './pages/casegen/MergeCasesPage'
import FlowchartPage from './pages/flowchart/FlowchartPage'
import SeqDiagProjectsPage from './pages/seqdiag/SeqDiagProjectsPage'
import SeqDiagWorkspacePage from './pages/seqdiag/SeqDiagWorkspacePage'
import ClassDiagProjectsPage from './pages/classdiag/ClassDiagProjectsPage'
import ClassDiagWorkspacePage from './pages/classdiag/ClassDiagWorkspacePage'
import ProjectListPage from './pages/projects/ProjectListPage'
import ProjectCreatePage from './pages/projects/ProjectCreatePage'
import ProjectWorkspacePage from './pages/projects/ProjectWorkspacePage'
import WorkbenchPage from './pages/workbench/WorkbenchPage'
import { useStore } from './stores/useStore'
import { useWebSocket } from './hooks/useWebSocket'

/** 旧执行路由 → 执行工作台（携带 URL 中的 projectId 查询参数） */
function WorkbenchRedirect({ to }: { to: string }) {
  const [params] = useSearchParams()
  const projectId = params.get('projectId')
  const version = params.get('version')
  const query = new URLSearchParams()
  if (projectId) query.set('projectId', projectId)
  if (version) query.set('version', version)
  const qs = query.toString()
  return <Navigate to={`${to}${qs ? `?${qs}` : ''}`} replace />
}

/** 旧路由 → 项目工作台阶段（单测 / 集成 / 用例生成等） */
function ProjectStageRedirect({ stage, tab }: { stage: string; tab?: string }) {
  const { projectId: paramId } = useParams<{ projectId?: string }>()
  const projectId = paramId || useStore.getState().projectId
  if (!projectId) return <Navigate to="/projects" replace />
  return <Navigate to={`/projects/${projectId}/${stage}${tab ? `?tab=${tab}` : ''}`} replace />
}

/** /aspice/edit/:projectId → /projects/:projectId/:stage（保留 ?stage=） */
function AspiceEditRedirect() {
  const { projectId = '' } = useParams<{ projectId: string }>()
  const [params] = useSearchParams()
  const stage = params.get('stage') || 'swe1'
  const tab = params.get('tab')
  return <Navigate to={`/projects/${projectId}/${stage}${tab ? `?tab=${tab}` : ''}`} replace />
}

function App() {
  useWebSocket()

  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          {/* 项目（P4 统一入口） */}
          <Route path="/projects" element={<ProjectListPage />} />
          <Route path="/projects/new" element={<ProjectCreatePage />} />
          <Route path="/projects/:projectId/:stage?" element={<ProjectWorkspacePage />} />
          <Route path="/platforms" element={<Navigate to="/config/workspace" replace />} />
          <Route path="/platform/profiles" element={<Navigate to="/config/workspace" replace />} />

          {/* 执行工作台 */}
          <Route path="/" element={<Navigate to="/workbench/execute" replace />} />
          <Route path="/workbench" element={<Navigate to="/workbench/execute" replace />} />
          <Route path="/workbench/execute" element={<WorkbenchPage key="execute" mode="execute" />} />
          <Route path="/workbench/unit" element={<WorkbenchPage key="unit" mode="unit" />} />
          <Route path="/workbench/integration" element={<WorkbenchPage key="integration" mode="integration" />} />
          <Route path="/workbench/logs/board" element={<BoardLogPage />} />
          {/* 单条用例详情（由执行测试页用例表格进入） */}
          <Route path="/cases/:caseKey" element={<CaseDetailPage />} />
          {/* 单元测试报告 / 集成测试报告 */}
          <Route path="/unittest/report" element={<UnitTestReportPage />} />
          <Route path="/integrationtest/report" element={<IntegrationTestReportPage />} />
          {/* 单元测试 / 集成测试用例生成 */}
          <Route path="/casegen/unit" element={<UnitTestGenPage />} />
          <Route path="/casegen/integration" element={<IntegrationTestGenPage />} />
          <Route path="/logs" element={<LogViewer />} />
          <Route path="/logs/board" element={<Navigate to="/workbench/logs/board" replace />} />
          <Route path="/config/ssh" element={<Navigate to="/workbench/execute" replace />} />
          <Route path="/config/workspace" element={<WorkspaceConfigPage />} />
          <Route path="/config/ai" element={<AIConfigPage />} />
          <Route path="/config/ai-prompts" element={<PromptConfigPage />} />
          <Route path="/config/cleanup" element={<CleanupConfigPage />} />
          <Route path="/tools/push" element={<FilePushPage />} />
          <Route path="/docs/manual" element={<ManualPage />} />
          {/* 记录报告（按项目过滤，入口保留） */}
          <Route path="/records/runs" element={<ExecutionHistoryPage />} />
          <Route path="/records/runs/:runId" element={<RunDetailPage />} />
          <Route path="/records/compare" element={<RunComparePage />} />
          <Route path="/records/reports" element={<ReportsPage />} />
          <Route path="/records/reports/:reportId" element={<ReportViewPage />} />
          <Route path="/casegen/merge" element={<MergeCasesPage />} />
          {/* 旧路由重定向（P4 §6.6） */}
          <Route path="/aspice/projects" element={<Navigate to="/projects" replace />} />
          <Route path="/aspice/new" element={<Navigate to="/projects/new" replace />} />
          <Route path="/aspice/edit/:projectId" element={<AspiceEditRedirect />} />
          <Route path="/unittest/run" element={<WorkbenchRedirect to="/workbench/unit" />} />
          <Route path="/unittest/config" element={<Navigate to="/config/workspace" replace />} />
          <Route path="/integrationtest/run" element={<WorkbenchRedirect to="/workbench/integration" />} />
          <Route path="/casegen" element={<ProjectStageRedirect stage="swe6" tab="casegen" />} />

          {/* 函数流程图 / 代码分析 */}
          <Route path="/flowchart" element={<FlowchartPage />} />
          <Route path="/seqdiag/projects" element={<SeqDiagProjectsPage />} />
          <Route path="/seqdiag/workspace/:projectId" element={<SeqDiagWorkspacePage />} />
          <Route path="/classdiag/projects" element={<ClassDiagProjectsPage />} />
          <Route path="/classdiag/workspace/:projectId" element={<ClassDiagWorkspacePage />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  )
}

export default App
