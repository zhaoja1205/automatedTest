# 统一项目 UI 修复与信息架构调整方案（P4 修正）

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 统一项目 UI 修复与信息架构调整方案 |
| 适用工程 | `test_runner_web` |
| 创建日期 | 2026-12-17 |
| 状态 | 待开发（交给 VS Code 编码代理实施） |
| 上游文档 | `backend/docs/swe1_6_link_and_platform_plan.md`（§6 UI 重布局）、`backend/docs/swe1_6_contracts.md` |

---

## 0. 背景

P1～P5 的后端能力和项目化页面已经落地，但实际使用中出现 3 个明显的交互问题，同时页面职责划分需要调整：

1. **执行工作台点不动**：顶部「执行工作台」Tab 点击后没有真正的工作台页面，最终落回项目列表或项目 SWE.6 页。
2. **切页回来丢项目上下文**：在项目工作台里切到其他页面后再回「项目」，回到的是项目列表（最初选项目的地方），而不是刚才的项目。
3. **执行相关工具被移出执行页**：板端日志、工作区文件清理等放到侧栏/配置页后，执行中要频繁跳转、页面卸载、状态丢失。

同时确定如下职责调整：

- **单元测试执行**从项目工作台提炼到「执行工作台」；
- **软件测试用例编写/生成/版本管理**留在项目中（SWE.6 阶段）；
- **执行结果**与项目关联（`project_id` + `case_version` 落库）；
- 集成测试执行同样进入「执行工作台」。

---

## 1. 问题定位（当前代码）

### 1.1 执行工作台无法进入

- `frontend/src/components/Layout.tsx`：`handleTabClick('workbench')` → `navigate('/')`；`WORKBENCH_SIDER_MENUS` 的「测试执行」key 也是 `/`。
- `frontend/src/App.tsx`：`<Route path="/" element={<HomeRedirect />} />`，`HomeRedirect`：
  - `store.projectId` 非空 → `/projects/${projectId}/swe6`；
  - 为空 → `/projects`。
- `Layout.tsx` 的 `activeTab` 判定：`path.startsWith('/projects')` → `'projects'`。因此即使跳到 `/projects/:id/swe6`，高亮仍是「项目」，执行工作台永远无法处于激活态。
- `store.projectId` 只在进入 SWE.6 阶段加载项目用例时通过 `setProject()` 设置，平时为空 → 点执行工作台几乎总是落 `/projects`。

**结论**：执行工作台缺少独立路由与独立页面；`/` 的用途与执行工作台冲突。

### 1.2 切页回来回到项目列表

- `Layout.tsx`：点「项目」顶栏 Tab 永远 `navigate('/projects')`；项目模块侧栏只有 `项目列表`、`新建项目`。
- `ProjectWorkspacePage.tsx`：左上角「项目列表」按钮 `navigate('/projects')`。
- `projectHelpers.ts` 只按项目记录了最后阶段（`localStorage: project.lastStage.<projectId>`），没有记录「最后打开的项目 ID」。
- `useStore.projectId` 是 SWE.6 会话变量，不是导航状态，不可复用为「当前项目」。

### 1.3 板端日志 / 文件清理不在执行页内

- `Dashboard.tsx` 工具条「板端日志」按钮：`navigate('/logs/board')` —— 整页路由跳转，Dashboard 卸载，执行筛选、勾选、执行中进度与日志面板状态丢失。
- 文件清理入口只在配置侧栏 `/config/cleanup`（`CleanupConfigPage.tsx`），执行中需要离开执行页去配置页操作再回来。
- `ProjectWorkspacePage.tsx` 的 SWE.6 阶段里嵌的是完整 `Dashboard`（含执行）+ `CaseGenPage`（用例生成）两个 Tab，运行态与资产编辑混在一个页面。

---

## 2. 目标信息架构

### 2.1 职责划分

| 模块 | 职责 | 内容 |
|---|---|---|
| **项目** | 定义与资产（不跑测试） | SWE.1–3 文档；SWE.4/5 测试目录绑定 + 用例清单；**SWE.6 用例编写/生成/版本管理/关联**（CaseGen 作为 SWE.6 主内容）；追溯；最近执行结果摘要 |
| **执行工作台** | 统一执行中心（跨项目运行） | 软件测试执行（SWE.6）、单元测试执行（SWE.4）、集成测试执行（SWE.5）、板端实时日志、执行记录、测试报告、合并测试用例 |
| **代码分析** | 保持不变 | 流程图 / 类图 / 时序图 |
| **配置** | 保持不变（管理入口） | AI、SSH、工作区、文件清理配置、文件推送、平台模板、说明书 |

### 2.2 路由规划

| 新路由 | 页面 | 说明 |
|---|---|---|
| `/workbench` | 重定向 → `/workbench/execute` | 执行工作台默认页 |
| `/workbench/execute` | 软件测试执行（SWE.6） | 复用 `Dashboard`，带执行上下文栏 |
| `/workbench/unit` | 单元测试执行（SWE.4） | 复用 `UnitTestRunPage`，带执行上下文栏 |
| `/workbench/integration` | 集成测试执行（SWE.5） | 复用 `IntegrationTestRunPage`，带执行上下文栏 |
| `/workbench/logs/board` | 板端实时日志（整页入口保留） | 同时在各执行页提供 Drawer 快捷入口 |
| `/records/runs`、`/records/reports` | 保持 | 默认按当前项目过滤 |
| `/projects/:projectId/:stage?` | 保持 | 项目工作台，阶段仍为 swe1..swe6 / trace |
| `/projects` | 保持 | 项目列表 |

旧路由处理：

- `/` → 重定向到 `/workbench/execute`（不再按 `store.projectId` 跳 SWE.6；若执行页需要项目上下文，由执行上下文栏自己处理，见 2.4）。
- `/logs/board` → 保留（或重定向 `/workbench/logs/board`），旧链接不能 404。
- `/unittest/run`、`/unittest/report`、`/integrationtest/run` → 改为重定向到 `/workbench/unit`、`/workbench/integration`（如 URL 带 `projectId` 则一并带到 query）。
- `/casegen` → `/projects/:projectId/swe6?tab=casegen`（保持现有 `ProjectStageRedirect`）。
- `Layout.tsx` 的 `activeTab` 判定增加：`path.startsWith('/workbench')` → `'workbench'`；`/logs`、`/records` 仍归 `workbench`。执行工作台侧栏菜单的 key 改为绝对路由（`/workbench/execute` 等），不要再用 `/`。

### 2.3 执行工作台页面结构

```
┌ 顶栏：项目 ▾（当前执行项目，可切换/可为空=临时会话）  版本：v3 ▾（SWE.6）｜ 测试目录（SWE.4/5） 平台/板卡 Tag ┐
│ SSH 状态 ●   [板端日志] [文件清理] [文件推送] 快捷按钮（Drawer / 新标签）                                       │
├────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│  侧栏：软件测试执行 / 单元测试执行 / 集成测试执行 / 板端实时日志 / 执行记录 / 测试报告 / 合并测试用例            │
├────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│  执行主体（Dashboard / UnitTestRunPage / IntegrationTestRunPage）                                                │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- 新建公共组件 `frontend/src/components/ExecutionContextBar.tsx`，三个执行页共用：
  - 项目下拉框（来自 `GET /api/projects/summary` 或现有项目列表接口）：选中后写入 `lastProjectId` 与 store 会话（`setProject` / 执行页所需的 projectId）；
  - SWE.6：用例版本下拉（`GET /api/projects/{id}/case-versions`），切换后按现有「从项目加载用例」流程加载；
  - SWE.4/5：显示当前绑定目录（来自 `GET /api/projects/{id}/stages` 或项目详情），可跳转项目对应阶段去绑定；
  - 平台/板卡 Tag、SSH 状态、快捷按钮；
  - 未选择项目时显示「临时会话」Tag，并提示「执行结果不会归属项目」。
- 执行结果归属：沿用现有链路——`session.project_id` + `case_version` 在 `history_store.save_run` 落库（表已有 `project_id` / `case_version` 列，`list_runs(project_id=...)` 可过滤）。若 SWE.6 执行入口从项目页跳来，必须先 `POST /api/cases/load-from-project` 并 `setProject`，再执行，确保 run 带项目归属。
- 项目工作台 SWE.6 阶段改为「用例资产」页：
  - 主内容：`CaseGenPage`（用例生成/上传/导入）与用例版本管理（版本列表、active 版本、保存到项目）；
  - 辅助卡片：「最近执行结果」（调用现有项目 run 列表接口按 project_id 取最近若干条，展示时间、版本、通过率；点击跳 `/records/runs/:runId`）；
  - 主操作按钮：「去执行」→ `/workbench/execute?projectId={id}&version={activeVersion}`；
  - 不再在项目页内嵌 `Dashboard` 执行界面。
- 项目工作台 SWE.4/5 阶段改为「绑定 + 清单」页：
  - 保留目录绑定输入与状态；
  - 展示该目录扫描到的用例数量/清单摘要（复用 `UnitTestRunPage` / `IntegrationTestRunPage` 的扫描接口，只读展示）；
  - 主操作：「去执行」→ `/workbench/unit?projectId={id}` 或 `/workbench/integration?projectId={id}`；
  - 不再在项目页里嵌完整执行页。

### 2.4 项目上下文记忆

新增 `frontend/src/pages/projects/projectHelpers.ts` 辅助（或在现有文件追加）：

```ts
const LAST_PROJECT_KEY = 'app.lastProjectId'
const LAST_ROUTE_BY_TAB_KEY = 'app.lastRouteByTab'  // { projects, workbench, analysis, config }

export function rememberLastProject(projectId: string): void   // 进入 /projects/:projectId/* 时调用
export function getLastProject(): string | null
export function rememberTabRoute(tab: string, path: string): void
export function getTabRoute(tab: string): string | null
```

规则：

- 进入项目工作台（`ProjectWorkspacePage` 挂载 / `projectId` 变化）时 `rememberLastProject(projectId)`；
- 点击顶栏「项目」Tab：
  - 有 `lastProjectId` → `navigate('/projects/' + lastProjectId + '/' + (getLastStage(lastProjectId) || ''))`（由工作台页自动落到启用阶段/上次阶段）；
  - 无 → `/projects`；
- 项目模块侧栏顶部增加一项「当前项目」（显示 `lastProject` 对应的项目名，点击即进入；若该项目不存在/已删除则回退到项目列表并清掉记录），下面保留「项目列表」「新建项目」；
- 项目工作台页头增加项目切换下拉（切换后同样 `rememberLastProject` 并跳到新项目对应阶段）；
- 顶栏四个 Tab 点击时先查 `getTabRoute(tab)` 有则恢复，没有才走默认路由；每次路由变化时 `rememberTabRoute(activeTab, pathname + search)`（项目 Tab 记住的是具体 `/projects/:id/:stage`）；
- `ProjectWorkspacePage` 左上角「项目列表」按钮改成面包屑：`项目 / {项目名} / {阶段名}`，其中「项目」回到项目列表（明确退出），「{项目名}」回到本项目当前阶段；
- 刷新页面/直接打开 URL 行为不变（路由参数已带 projectId/stage）；浏览器返回键正常工作。

### 2.5 板端日志与文件清理快捷化

- 在 `ExecutionContextBar`（以及 `Dashboard` 原工具条位置）提供快捷按钮：
  - **板端日志**：打开执行页内 `Drawer`（宽 80%）内嵌 `BoardLogPage` 组件（不跳路由、不卸载执行页）。`BoardLogPage` 若依赖路由参数/全局 store，保持原样复用；`/workbench/logs/board` 整页入口保留。
  - **文件清理**：打开 `Drawer` 显示当前清理配置摘要、统计（`getCleanupStats`）、「立即清理」按钮（Popconfirm 后调用 `runCleanupNow`，展示清理结果）、自动清理开关（`getCleanupConfig` / `setCleanupConfig` 或跳转 `/config/cleanup` 的链接「更多设置」）。复用 `CleanupConfigPage.tsx` 里已有的 API 调用与文案。
  - **文件推送**：`navigate('/tools/push')` 或新标签打开均可（配置页保留）。
- 执行页的 Drawer 打开/关闭不能重置用例勾选、筛选、执行日志；`Dashboard` 必须保持挂载。
- 执行中顶栏 Header 增加「运行中」指示（如使用 `store.isRunning` 显示 Badge/文字），切到其他 Tab 再回来可看到仍在运行。

---

## 3. 改造任务清单

### P0：修现有问题（必须）

| # | 任务 | 涉及文件 | 验收 |
|---|---|---|---|
| 0-1 | 执行工作台独立路由：`/workbench` 重定向 `/workbench/execute`；新增 `/workbench/execute`、`/workbench/unit`、`/workbench/integration`；`/` 重定向 `/workbench/execute`；`Layout.tsx` 的 `activeTab` 把 `/workbench/*` 归到 `workbench`；侧栏菜单 key 改为绝对路径 | `frontend/src/App.tsx`、`frontend/src/components/Layout.tsx`、新增 `frontend/src/pages/workbench/WorkbenchLayout.tsx`（或直接在 App 路由组织） | 顶部「执行工作台」可点击进入，高亮正确；侧栏「测试执行」进入 `/workbench/execute` |
| 0-2 | 项目上下文记忆：`lastProjectId` 持久化；顶栏「项目」优先回上次项目+阶段；项目侧栏加「当前项目」；页头加项目切换下拉；页头改面包屑 | `frontend/src/pages/projects/projectHelpers.ts`、`Layout.tsx`、`ProjectWorkspacePage.tsx`、`ProjectListPage.tsx` | 打开项目 → 切到「配置」→ 点「项目」→ 回到刚才项目刚才阶段；点面包屑「项目」才回列表 |
| 0-3 | 板端日志 Drawer：执行页工具条「板端日志」不再 `navigate('/logs/board')`，改为 Drawer 内嵌 `BoardLogPage`；`/workbench/logs/board` 整页入口保留 | `frontend/src/pages/Dashboard.tsx`、`Layout.tsx`、`BoardLogPage.tsx` | 执行中打开/关闭板端日志，执行页不卸载、勾选与筛选不丢 |
| 0-4 | 文件清理 Drawer：执行上下文栏提供快捷按钮，显示统计 + 立即清理 + 自动清理开关（复用现有 API），提供「更多设置」跳 `/config/cleanup` | 新增 `frontend/src/components/CleanupDrawer.tsx`、`ExecutionContextBar.tsx` | 执行中可完成清理，无需离开执行页 |
| 0-5 | 修复 `ProjectWorkspacePage.tsx` 切换版本用 `setTimeout(..., 800)` 刷新汇总的写法：改为「会话加载完成后触发 `refresh()`」 | `frontend/src/pages/projects/ProjectWorkspacePage.tsx` | 切换用例版本后汇总数据立即正确刷新，无固定延迟 |

### P1：职责调整（本轮主要目标）

| # | 任务 | 涉及文件 | 验收 |
|---|---|---|---|
| 1-1 | 新增 `ExecutionContextBar`：项目下拉、SWE.6 版本下拉、SWE.4/5 绑定目录显示、平台/板卡、SSH、快捷工具；支持 `?projectId=`、`?version=` 初始化 | 新增 `frontend/src/components/ExecutionContextBar.tsx`，新增 `frontend/src/pages/workbench/WorkbenchPage.tsx`（承载三种执行页切换） | 三个执行页顶部都能切换项目/版本；URL 参数可直达；未选项目显示「临时会话」 |
| 1-2 | 软件测试执行移入 `/workbench/execute`：复用 `Dashboard`，进入时按所选项目+版本加载用例并 `setProject`；执行结果带 `project_id`、`case_version` | `WorkbenchPage.tsx`、`Dashboard.tsx`（仅按需调整 props/初始加载）、`api/testProjectApi.ts` | 从项目页「去执行」跳转后直接可执行；执行记录在 `/records/runs` 按项目能查到；项目工作台「最近执行」能看到 |
| 1-3 | 单元测试执行移入 `/workbench/unit`：复用 `UnitTestRunPage`，页面顶部带执行上下文栏；项目绑定目录来自项目；未绑定项目时保留原有本地目录模式 | `WorkbenchPage.tsx`、`UnitTestRunPage.tsx` | 项目内 SWE.4「去执行」跳到工作台并自动填好目录；未绑定项目时行为与旧版一致 |
| 1-4 | 集成测试执行移入 `/workbench/integration`：同上 | `WorkbenchPage.tsx`、`IntegrationTestRunPage.tsx` | 同 1-3 |
| 1-5 | 项目 SWE.6 阶段改为「用例资产」页：保留 `CaseGenPage` 与版本管理；新增「最近执行结果」卡片；主按钮「去执行」；移除内嵌 `Dashboard` | `frontend/src/pages/projects/ProjectWorkspacePage.tsx` | 项目 SWE.6 内可编写/生成/保存用例、切换/查看版本；不再嵌入执行界面 |
| 1-6 | 项目 SWE.4/5 阶段改为「绑定 + 用例清单摘要」页：保留绑定；展示扫描到的用例数量/摘要（只读）；主按钮「去执行」；移除内嵌完整执行页 | `ProjectWorkspacePage.tsx`、`UnitTestRunPage.tsx`、`IntegrationTestRunPage.tsx` | 项目页只做绑定和查看，执行统一在工作台 |
| 1-7 | 记录/报告页默认按当前项目过滤，提供「全部项目」切换；项目工作台展示最近执行摘要 | `pages/ExecutionHistoryPage.tsx`、`pages/ReportsPage.tsx`、`ProjectWorkspacePage.tsx` | 从项目进入记录页默认只看本项目；可切全部 |
| 1-8 | 旧路由兼容：`/unittest/run`、`/unittest/report`、`/integrationtest/run` 重定向到 `/workbench/unit`、`/workbench/integration`；`/logs/board` 保留或重定向到 `/workbench/logs/board` | `App.tsx` | 旧书签/旧入口不 404 |

### P2：细节规范

| # | 任务 | 说明 |
|---|---|---|
| 2-1 | 路由命名统一 | `/projects/*`、`/workbench/*`、`/analysis/*`（现有 `/flowchart`、`/classdiag`、`/seqdiag` 可暂留）、`/config/*` |
| 2-2 | 状态色与文案统一 | 在 `constants/stageStatus.ts` 扩展 Pass / Fail / NT / BLOCK / Unresolved / HwMismatch 的统一色值与中文名，页面不再各自写死 |
| 2-3 | 执行页全局运行指示 | Header 显示运行中 Badge（`store.isRunning`），切 Tab 回来后状态不丢 |
| 2-4 | 空态与不可用说明 | 所有禁用按钮带 Tooltip 原因；无项目时的执行页给「选择项目 / 继续临时会话」空态，不静默跳回列表 |
| 2-5 | 项目列表补充信息 | 每项增加「继续上次阶段」、最近执行时间、未覆盖需求数（后端 `list_all_projects`/`/api/projects/summary` 已有字段可用） |

---

## 4. 约束与注意事项

- **执行独立性不变**：任何执行页不要求 SWE.1–3 数据存在；项目可只启用部分阶段。
- **不新增后端接口依赖**：本轮以复用现有接口为主（`/api/projects/summary`、`/api/projects/{id}/case-versions`、`/api/projects/{id}/stages`、`/api/cases/load-from-project`、历史记录已有 `project_id` 过滤、`getCleanupStats/runCleanupNow`）。若发现缺字段，优先在现有接口追加字段，不破坏旧响应（遵守 `tests/fixtures/contract_baseline.json` 快照：只新增不删除）。
- **旧路由必须保留重定向**，避免旧书签、旧页面链接 404。
- **`Dashboard.tsx` 是全工程最复杂的页面**：本轮尽量不重构其内部逻辑，只改挂载位置与工具条按钮行为（板端日志 Drawer 化、上下文栏）；执行页挂载后不能因切换 Tab 被反复卸载导致状态丢失（避免 `destroyInactiveTabPane` 类行为）。
- **UI 状态保持**：项目工作台切阶段（SWE.x ↔ trace）不丢当前项目；执行工作台切子页（execute ↔ unit ↔ integration）时上下文栏选择保留（store 或 localStorage 记 `workbench.projectId`）。
- **未绑定项目的会话**：保留 `store.projectId` 为空时的临时执行模式；执行页头部明确显示「临时会话，结果不归属项目」。
- 完成后跑：
  - `cd frontend && npm run build`（注意：`p0_baseline.md` 记录的 `Swe1Step.tsx` / `IngestWizard.tsx` 两处既有 TS 错误已在本轮之前修复，若仍出现需确认归属）；
  - `cd backend && ./venv/bin/python -m pytest -q`（基线：1021 passed，1 个既有失败 `test_class_uml_emit.py::test_placeholder_when_parent_missing`）；
  - `cd backend && ./venv/bin/python scripts/snapshot_api_contract.py --check tests/fixtures/contract_baseline.json`。

---

## 5. 验收清单（用户视角）

1. 顶部点「执行工作台」→ 直接进入软件测试执行页（`/workbench/execute`），顶部 Tab 高亮正确。
2. 执行工作台侧栏可见：软件测试执行、单元测试执行、集成测试执行、板端实时日志、执行记录、测试报告、合并测试用例；均可正常进入。
3. 在项目工作台打开任意项目（例如项目 SWE.3），切到「配置」或「执行工作台」，再点「项目」→ 直接回到刚才的项目、刚才的阶段；点面包屑「项目」才回项目列表。
4. 项目 SWE.6 阶段里可以写用例、生成用例、管理版本；点「去执行」进入 `/workbench/execute?projectId=...&version=...` 并带出该项目和版本；执行完成后执行记录带该项目归属，项目页「最近执行」可见。
5. 项目 SWE.4/5 阶段里只做目录绑定与查看；点「去执行」跳到 `/workbench/unit` 或 `/workbench/integration` 并带出目录；可在执行工作台正常执行。
6. 在软件测试执行页执行过程中，点「板端日志」弹出 Drawer，能看到实时日志；关闭 Drawer 后执行进度、勾选、筛选、日志都还在。
7. 在同一执行页点「文件清理」Drawer，可看统计并「立即清理」，无需跳到配置页；「更多设置」可跳 `/config/cleanup`。
8. 切到别的顶栏 Tab 再回来，执行页仍是刚才的项目/版本/子页。
9. `npm run build` 通过；后端 pytest 与契约快照无新增失败。
