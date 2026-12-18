import { BrowserRouter, Routes, Route } from 'react-router-dom'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import CaseDetailPage from './pages/CaseDetailPage'
import LogViewer from './pages/LogViewer'
import BoardLogPage from './pages/BoardLogPage'
import SSHConfigPage from './pages/SSHConfigPage'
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
import CaseGenPage from './pages/casegen/CaseGenPage'
import UnitTestGenPage from './pages/casegen/UnitTestGenPage'
import MergeCasesPage from './pages/casegen/MergeCasesPage'
import UnitTestRunPage from './pages/unittest/UnitTestRunPage'
import IntegrationTestGenPage from './pages/casegen/IntegrationTestGenPage'
import IntegrationTestRunPage from './pages/integrationtest/IntegrationTestRunPage'
import IntegrationTestReportPage from './pages/integrationtest/IntegrationTestReportPage'
import UnitTestReportPage from './pages/unittest/UnitTestReportPage'
import UnitTestConfigPage from './pages/unittest/UnitTestConfigPage'
import AspiceProjectsPage from './pages/aspice/AspiceProjectsPage'
import AspiceWizardPage from './pages/aspice/AspiceWizardPage'
import FlowchartPage from './pages/flowchart/FlowchartPage'
import SeqDiagProjectsPage from './pages/seqdiag/SeqDiagProjectsPage'
import SeqDiagWorkspacePage from './pages/seqdiag/SeqDiagWorkspacePage'
import ClassDiagProjectsPage from './pages/classdiag/ClassDiagProjectsPage'
import ClassDiagWorkspacePage from './pages/classdiag/ClassDiagWorkspacePage'
import { useWebSocket } from './hooks/useWebSocket'

function App() {
  useWebSocket()

  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          {/* 运行测试模块 */}
          <Route path="/" element={<Dashboard />} />
          <Route path="/cases/:caseKey" element={<CaseDetailPage />} />
          <Route path="/logs" element={<LogViewer />} />
          <Route path="/logs/board" element={<BoardLogPage />} />
          <Route path="/config/ssh" element={<SSHConfigPage />} />
          <Route path="/config/workspace" element={<WorkspaceConfigPage />} />
          <Route path="/config/ai" element={<AIConfigPage />} />
          <Route path="/config/ai-prompts" element={<PromptConfigPage />} />
          <Route path="/config/cleanup" element={<CleanupConfigPage />} />
          <Route path="/tools/push" element={<FilePushPage />} />
          <Route path="/docs/manual" element={<ManualPage />} />
          {/* 记录报告（已并入软件测试模块，路由不变） */}
          <Route path="/records/runs" element={<ExecutionHistoryPage />} />
          <Route path="/records/runs/:runId" element={<RunDetailPage />} />
          <Route path="/records/compare" element={<RunComparePage />} />
          <Route path="/records/reports" element={<ReportsPage />} />
          <Route path="/records/reports/:reportId" element={<ReportViewPage />} />
          {/* 软件测试模块（用例生成） */}
          <Route path="/casegen" element={<CaseGenPage />} />
          <Route path="/casegen/merge" element={<MergeCasesPage />} />
          {/* 单元测试模块 */}
          <Route path="/casegen/unit" element={<UnitTestGenPage />} />
          <Route path="/unittest/run" element={<UnitTestRunPage />} />
          <Route path="/unittest/report" element={<UnitTestReportPage />} />
          <Route path="/unittest/config" element={<UnitTestConfigPage />} />
          {/* 集成测试模块 */}
          <Route path="/casegen/integration" element={<IntegrationTestGenPage />} />
          <Route path="/integrationtest/run" element={<IntegrationTestRunPage />} />
          <Route path="/integrationtest/report" element={<IntegrationTestReportPage />} />
          {/* ASPICE 文档模块 */}
          <Route path="/aspice/projects" element={<AspiceProjectsPage />} />
          <Route path="/aspice/new" element={<AspiceWizardPage />} />
          <Route path="/aspice/edit/:projectId" element={<AspiceWizardPage />} />
          {/* 函数流程图模块 */}
          <Route path="/flowchart" element={<FlowchartPage />} />
          {/* 函数时序图模块 */}
          <Route path="/seqdiag/projects" element={<SeqDiagProjectsPage />} />
          <Route path="/seqdiag/workspace/:projectId" element={<SeqDiagWorkspacePage />} />
          {/* 类图分析模块 */}
          <Route path="/classdiag/projects" element={<ClassDiagProjectsPage />} />
          <Route path="/classdiag/workspace/:projectId" element={<ClassDiagWorkspacePage />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  )
}

export default App
