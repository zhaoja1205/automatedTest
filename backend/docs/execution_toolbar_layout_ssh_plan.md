# 软件测试执行页工具栏布局优化 + SSH 配置入口迁移方案

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 软件测试执行页工具栏布局优化与 SSH 配置入口迁移方案 |
| 适用工程 | `test_runner_web`（前端 React + Ant Design） |
| 创建日期 | 2026-12-21 |
| 状态 | 待评审 → 交开发实施 |
| 相关代码 | `frontend/src/pages/Dashboard.tsx`、`frontend/src/components/ExecutionContextBar.tsx`、`frontend/src/pages/workbench/WorkbenchPage.tsx`、`frontend/src/pages/SSHConfigPage.tsx`、`frontend/src/components/Layout.tsx`、`frontend/src/App.tsx`、`frontend/src/stores/useStore.ts`、`frontend/src/utils/sshConfigStorage.ts` |

---

## 1. 背景

软件测试执行页（`/workbench/execute`，`Dashboard.tsx`）工具栏按钮数量多、重复且没有分组：

- 顶栏上下文栏（`ExecutionContextBar.tsx`，`WorkbenchPage.tsx:314` 渲染，SWE.6 / 单元测试 / 集成测试三个执行页共用）已有：项目下拉、用例版本下拉、SSH 状态 Tag、板端日志、文件清理、文件推送；
- `Dashboard.tsx` 的工具栏（约 2005-2150 行）又放了：项目/用例版本 Tag、版本号输入、上传用例、日志草稿箱、板端日志、文件清理、开始执行、停止、dry-run 验证、查看执行命令、下载测试报告、下载测试用例、生成摘要报告、AI 批量分析、AI 报告；
- 「板端日志」「文件清理」两处重复；项目/版本信息两处重复；执行、用例、结果、AI、工具类按钮平铺混排，视觉权重相同。

同时 SSH 配置入口在 `配置 → SSH 连接`（`/config/ssh`，`SSHConfigPage.tsx`），而 SSH 实际只在测试执行相关场景（执行、板端日志、文件推送）使用，入口位置与实际使用场景不一致。

目标：

1. 在不减少功能的前提下，按“上下文 / 主操作 / 分组操作”重组工具栏，去重、降低首屏按钮密度；
2. 将 SSH 配置入口迁移到软件测试执行页（三个执行页共用的上下文栏），配置菜单中的 SSH 入口移除。

---

## 2. 现状代码定位

| 位置 | 内容 |
|---|---|
| `components/ExecutionContextBar.tsx` | 项目下拉、版本下拉、平台/板端/SSH 状态 Tag、板端日志/文件清理抽屉、文件推送按钮；已含 `sshStatus` 读取（:57-60）与 Tag（:130-131） |
| `pages/Dashboard.tsx:2005-2150` | SWE.6 执行页工具栏：项目/版本 Tag、版本号输入、上传用例、日志草稿箱、板端日志、文件清理、开始执行、停止、dry-run、查看执行命令、下载测试报告、下载测试用例、生成摘要报告、AI 批量分析、AI 报告 |
| `pages/workbench/WorkbenchPage.tsx:314` | 三个执行页共用 `ExecutionContextBar`，`mode` 为 `execute/unit/integration` |
| `pages/SSHConfigPage.tsx` | SSH 配置独立页面：多套配置存 localStorage（`utils/sshConfigStorage.ts`：`loadSSHProfiles` / `saveSSHProfiles` / `normalizeSSHConfig` 等），表单字段 `SSHConfig & { name }`，调 `getSSHConfig` / `setSSHConfig` / `testSSHConnection`，写 `useStore.setSSHConfig` / `setSSHStatus` |
| `components/Layout.tsx:70` | 配置菜单 `{ key: '/config/ssh', label: 'SSH 连接' }` |
| `components/Layout.tsx:154-157, 293-295` | 顶栏右侧 SSH 状态指示（`sshStatus.connected / tested`） |
| `App.tsx:84` | 路由 `/config/ssh` → `<SSHConfigPage />` |
| `stores/useStore.ts:447-448` | `setSSHConfig` / `setSSHStatus` |

---

## 3. 工具栏布局改造方案

### 3.1 目标结构

`Dashboard.tsx` 工具栏改为 **一个 Card，内部三段（小屏自动换行）**：

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ 左：上下文                          │ 中：主操作                │ 右：分组操作            │
│ 项目 [benz (PREDEV) ▾]              │ [▶ 开始执行] [■ 停止]      │ 用例 ▾  结果 ▾  AI ▾  工具 ▾ │
│ 用例版本 [V5.0（生效） ▾]  版本号 [ ] │ [dry-run 验证] [</> 命令] │                         │
│ [SSH 已连接 ●]                      │                          │                         │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

- 项目下拉、用例版本下拉直接复用 `ExecutionContextBar` 现有选择器（`WorkbenchPage` 传入的 `projects` / `versions` / `version` / `onVersionChange`），**删除** `Dashboard.tsx` 中重复的「项目：xxx」「用例版本：xxx」Tag；
- 版本号输入框移到用例版本下拉右侧（仅在已绑定项目时显示），保留原 Tooltip 提示；
- 删掉 `Dashboard.tsx` 工具栏中的「板端日志」「文件清理」按钮（`ExecutionContextBar` 已有），如需在 `Dashboard` 保留入口则改由 `ExecutionContextBar` 唯一提供；
- 主操作始终可见：
  - **开始执行**（primary，保留 disabled 条件 `store.isRunning || selectedCount === 0`）
  - **停止**（danger，保留 disabled 条件）
  - **dry-run 验证**（保留 loading / disabled / Tooltip）
  - **查看执行命令**（改为图标按钮 + Tooltip，或收进主操作右侧，保留 disabled 条件）
- 分组操作使用 AntD `Dropdown`（`menu={{ items }}`），按钮统一为 `更多` 风格 `Button`（图标 + 文字 + `DownOutlined`）：

| 分组 | 菜单项 | 原按钮 | 保留的状态/禁用逻辑 |
|---|---|---|---|
| 用例 ▾ | 上传用例（`Upload` 包裹 `beforeUpload={handleUpload}`）、下载测试用例 | 同名 | `loading`、`exportingCases`、`disabled={store.testCases.length === 0}` |
| 结果 ▾ | 下载测试报告、生成摘要报告 | 同名 | `disabled={!hasExecutedResults}`、`generatingSummaryReport`、`disabled={store.isRunning \|\| allSelectedCount === 0}` |
| AI ▾ | AI 批量分析、AI 报告 | 同名 | `aiBatchAnalyzing`、FAIL/REVIEW 判断、`disabled={store.isRunning \|\| store.testCases.length === 0}` |
| 工具 ▾ | 日志草稿箱（带 `Badge count={draftCount}`）、板端日志（运行中 `Badge dot`）、文件清理、文件推送 | 草稿箱来自 Dashboard，其余来自 ExecutionContextBar | 抽屉/弹窗状态不变 |

> 说明：`Upload` 组件放在 `Dropdown` 菜单项里需要把 `Upload` 作为菜单项 `label` 包裹一个 `Button type="text"`（或保留一个隐藏的 `Upload` 实例由菜单 `onClick` 触发 `input.click()`），实现时注意 `beforeUpload` 返回 `false` 阻止默认上传行为保持与现在一致。

### 3.2 可选替代（若不想用下拉）

如果更偏好一眼可见，可用两行布局：
- 第一行：上下文 + 主操作；
- 第二行：左侧 `用例` / `结果` / `AI` / `工具` 四个 `Segmented` 或带分隔线的 `Space` 分组，每组内为 `type="text"` 或 `size="small"` 按钮。

推荐使用 **Dropdown 分组**，首屏只保留 4～5 个高频按钮。

### 3.3 不改变的行为

- 所有按钮的 `onClick`、loading、disabled、Tooltip 文案、抽屉/弹窗状态（`draftBoxOpen`、`boardLogOpen`、`cleanupOpen`、`downloadDialog`、`AIReportOpen`、`previewCommandKeys` 等）保持原逻辑；
- 上传用例、下载测试报告、生成摘要报告等接口调用不变；
- 单元测试执行 / 集成测试执行页只通过共享的 `ExecutionContextBar` 受益于 SSH 入口变化，工具栏布局本次只改 `Dashboard.tsx`（SWE.6），SWE.4/5 页面按需后续复用。

---

## 4. SSH 配置入口迁移方案

### 4.1 目标

- SSH 配置入口从 `配置 → SSH 连接` 移到执行工作台上下文栏（`ExecutionContextBar`），点击「SSH 已连接/未连接」状态 Tag 打开右侧 `Drawer` 完成配置、测试连接、保存；
- 配置侧边菜单移除「SSH 连接」项；`/config/ssh` 路由保留为重定向（兼容旧书签），或保留页面但菜单不展示；
- 顶栏右侧全局 SSH 状态指示保留（`Layout.tsx:293-295`），仅作状态展示。

### 4.2 组件拆分

1. 新增 `frontend/src/components/SSHConfigPanel.tsx`：
   - 从 `pages/SSHConfigPage.tsx` 抽出表单与多配置管理逻辑（`profiles`、`activeId`、`persistProfiles`、测试连接、保存、切换配置、新增/删除配置），只渲染表单内容，不包含页面级 `Card`/标题；
   - props：`{ onSaved?: () => void }`；内部继续使用 `loadSSHProfiles` / `saveSSHProfiles` / `normalizeSSHConfig` / `getSSHConfig` / `setSSHConfig` / `testSSHConnection` 和 `useStore` 的 `setSSHConfig` / `setSSHStatus`；
   - 保存成功后调用 `onSaved`（用于关闭 Drawer 或刷新状态）。
2. `pages/SSHConfigPage.tsx` 改为薄包装：`<Card><SSHConfigPanel /></Card>`（保留页面用于 `/config/ssh` 重定向前的兜底），或直接把路由重定向到 `/workbench/execute`。
3. `components/ExecutionContextBar.tsx`：
   - 将 SSH 状态 `Tag`（:130-131）改为可点击 `Button`/`Tag`（`style={{ cursor: 'pointer' }}` + `Tooltip title="点击配置 SSH 连接"`），点击 `setSshConfigOpen(true)`；
   - 增加 `<Drawer title="SSH 连接配置" width={720} open={sshConfigOpen} onClose={...} destroyOnClose>`，内容为 `<SSHConfigPanel onSaved={...} />`；
   - Drawer 打开时可保留现有 `sshStatus` 展示；保存后由 store 更新顶栏状态点。
4. `components/Layout.tsx`：从 `CONFIG_SIDER_MENUS` 删除 `{ key: '/config/ssh', label: 'SSH 连接' }`；同步移除 `selectedKey` 中 `/config/ssh` 分支（可保留无副作用）。
5. `App.tsx`：`/config/ssh` 改为 `<Navigate to="/workbench/execute" replace />`（需引入 `Navigate`），或保留 `<SSHConfigPage />` 但菜单已不可达——推荐重定向。

### 4.3 兼容性

- SSH 配置仍存后端（`getSSHConfig`/`setSSHConfig`）与浏览器 localStorage 多 profile，执行、板端日志、文件推送等所有依赖 SSH 的页面读取方式不变；
- 顶栏 SSH 状态指示、`ExecutionContextBar` 状态 Tag 数据源（`useStore.sshStatus`）不变；
- 用户已有的 localStorage profile 不迁移、不丢失。

---

## 5. 改造任务清单

### P0：布局重组 + SSH 入口迁移

| # | 任务 | 涉及文件 | 验收 |
|---|---|---|---|
| 0-1 | 拆分 `SSHConfigPanel`，`SSHConfigPage` 改为薄包装 | 新增 `frontend/src/components/SSHConfigPanel.tsx`；改 `frontend/src/pages/SSHConfigPage.tsx` | 独立页面 `/config/ssh` 仍可用；保存/测试连接/多 profile 行为不变 |
| 0-2 | `ExecutionContextBar` 的 SSH 状态 Tag 改为可点击，打开 Drawer 嵌入 `SSHConfigPanel`；保存后刷新状态 | `frontend/src/components/ExecutionContextBar.tsx` | 点击「SSH 未连接/已连接」弹出配置抽屉；保存后 Tag 与顶栏状态点同步变化；SWE.6/单元/集成三个执行页均生效 |
| 0-3 | 配置菜单移除「SSH 连接」，`/config/ssh` 重定向到 `/workbench/execute` | `frontend/src/components/Layout.tsx`、`frontend/src/App.tsx` | 配置菜单无 SSH 项；访问 `/config/ssh` 跳转执行页 |
| 0-4 | 重排 `Dashboard.tsx` 工具栏：左上下文（项目/版本下拉来自 `ExecutionContextBar` 已有 props + 版本号输入）、中主操作（开始/停止/dry-run/查看命令）、右分组下拉（用例/结果/AI/工具）；删除重复的「项目/用例版本」Tag、「板端日志」「文件清理」按钮 | `frontend/src/pages/Dashboard.tsx` | 截图级验收：首屏按钮 ≤ 5 个主按钮 + 4 个分组下拉；所有原功能可从下拉到达；无重复入口 |
| 0-5 | 若 `Dashboard` 的上下文选择器依赖 `WorkbenchPage` 传入的 props：确认 `WorkbenchPage.tsx:314` 已把 `projects/versions/version/onVersionChange/projectId` 传给子页面，必要时补齐；`Dashboard` 内部不再自行渲染项目 Tag 跳转 | `frontend/src/pages/workbench/WorkbenchPage.tsx`、`Dashboard.tsx` | 切换项目/版本后工具栏与执行逻辑一致；未选项目时仍显示「未绑定项目」提示（或由上下文栏统一展示） |

### P1：体验细节

| # | 任务 | 说明 |
|---|---|---|
| 1-1 | 分组下拉项中带图标与快捷键提示；草稿箱 Badge 数字、板端日志运行中红点在菜单项上保留 | `Dropdown` 的 `items` 支持 `icon` |
| 1-2 | 小屏（< 1200px）自动换行为两行；主操作按钮不折进下拉 | 使用 `Space wrap` + 响应式样式 |
| 1-3 | 单元测试执行 / 集成测试执行页工具栏如同样冗余，复用同一分组组件 `ExecutionToolbar` | 可选，P1 |
| 1-4 | `SSHConfigPanel` 在 Drawer 内显示当前配置名与「当前生效」标识；保存后 Toast「SSH 配置已保存」 | 与现有页面提示一致 |

### P2：回归验证

| # | 任务 | 验收 |
|---|---|---|
| 2-1 | `cd frontend && npm run build` | 无 TypeScript / 构建错误 |
| 2-2 | 手工回归：上传用例、开始/停止、dry-run、查看执行命令、下载测试报告、下载测试用例、生成摘要报告、AI 批量分析、AI 报告、日志草稿箱、板端日志、文件清理、文件推送 | 全部入口可达、状态/禁用逻辑与原行为一致 |
| 2-3 | 手工回归：SSH 配置新增/切换/测试连接/保存；刷新页面后 localStorage profiles 保留；顶栏状态点正确 | 通过 |
| 2-4 | 路由回归：`/config/ssh` 重定向、配置菜单选中态正确、执行页选中态正确 | 通过 |

---

## 6. 验收清单（用户视角）

1. 打开「执行工作台 → 软件测试执行」：工具栏第一行只看到 项目、用例版本、版本号、SSH 状态、开始执行、停止、dry-run 验证、查看执行命令，以及 用例/结果/AI/工具 四个分组下拉；
2. 不再出现重复的「项目/用例版本 Tag」「板端日志」「文件清理」按钮；
3. 四个分组下拉中的每一项功能与改造前一致（含 loading、disabled、Tooltip、Badge）；
4. 点击「SSH 未连接/已连接」直接弹出 SSH 配置抽屉，可完成配置、测试、保存；保存后状态即时更新；
5. 顶部「配置」菜单中不再有「SSH 连接」；访问旧地址 `/config/ssh` 自动跳到执行页；
6. 单元测试执行、集成测试执行页的上下文栏同样可以点开 SSH 配置；
7. 前端构建通过，上述手工回归全部通过。
