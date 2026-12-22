# 工作区配置平台化合并方案（v2：测试人员/版本移到执行页，取消双 Tab 统一为一页配置）

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 工作区配置平台化合并方案 v2 |
| 适用工程 | `test_runner_web` |
| 创建日期 | 2026-12-22 |
| 状态 | 待评审 → 交开发实施 |
| 相关代码 | `frontend/src/pages/WorkspaceConfigPage.tsx`、`frontend/src/pages/Dashboard.tsx`、`frontend/src/components/ExecutionContextBar.tsx`、`frontend/src/pages/PlatformsPage.tsx`、`frontend/src/pages/projects/ProjectCreatePage.tsx`、`frontend/src/utils/workspaceStorage.ts`、`frontend/src/types/index.ts`、`frontend/src/api/axios.ts`、`frontend/src/api/projectApi.ts`、`backend/app/api/routes.py`（`/workspace/config`）、`backend/app/api/platform_routes.py`、`backend/app/core/platform_store.py`、`backend/app/core/executor_adapter.py`、`backend/app/core/history_store.py`、`backend/app/core/report_generator.py` |

---

## 1. 结论（相对 v1 的调整）

v1 方案把工作区配置拆成「个人设置」+「平台配置」两个 Tab。根据反馈调整为：

1. **`tester_name`（测试人员）、`test_version`（测试版本）从工作区配置移出**：
   - `tester_name` 移到「执行工作台 → 软件测试执行」页，作为执行参数直接填写；
   - `test_version` **去掉**：用例已有「用例版本」（`case_version`，如 `v5.0` / `V5.0（生效）`），报告与执行记录中的“测试版本”统一使用用例版本，不再单独维护一份；
2. **其余工作区配置项**（路径覆盖、日志图片渲染、输出目录、单元测试默认目录等）**基本只在换项目/换平台时才变**，因此与平台差异（板卡事实、判定规则、用例模板）放在**同一个页面、同一次保存**中管理；
3. **不再分两个 Tab**：工作区配置改为一页「平台与工作区配置」，内部用分组卡片/折叠面板区分「平台配置（板卡与判定）」和「执行与报告设置」，内容多时用折叠分组而不是 Tab；
4. 平台模板独立页下线，数据与编辑能力并入该页面；平台模板向导（表单向导生成配置）方案继续适用。

---

## 2. 数据归属调整

### 2.1 字段去留

| 原工作区配置字段 | 调整 | 说明 |
|---|---|---|
| `tester_name` | **移到执行页** | 执行页工具栏增加「测试人员」输入（小输入框，默认读上次保存值），执行时作为本次执行的 `tester_name` 写入 run / 报告 / BugList；工作区配置不再展示该字段（保留字段兼容读取，可作默认值） |
| `test_version` | **去掉** | 执行记录、报告、BugList 的“版本”改用当前用例版本 `case_version`（无项目/无用例版本时为空或 `-`）；工作区配置删除该输入框；历史数据中已有的 `test_version` 字段保留只读兼容，新执行不再写入用户手填值（或写入 `case_version`） |
| `default_remote_path`、`nito_override_*`、`image_storage_*`、`image_download_*`、`cam_rotate_cfg_*`、`log_*`、`judge_log_max_kb`、`case_log_max_kb`、`auto_save`、`output_dir`、`unit_test_root`、`unit_test_environment`、`generate_bug_list` | **保留，行为不变** | 仅与平台配置合并到同一页，分组展示；保存逻辑、localStorage 合并逻辑不变 |

### 2.2 测试版本去掉后的数据来源

| 使用位置 | 现在 | 调整后 |
|---|---|---|
| `executor_adapter.py:1788-1789` 执行时给用例填 `test_version` | 取 `workspace.test_version` | 取当前会话 `case_version`（无则空） |
| `history_store` run 记录 `test_version` | 来自 workspace | 写入 `case_version`（或另存 `case_version` 字段，`test_version` 列保留兼容） |
| `report_generator.py` 报告封面“版本” | `run_data.test_version` | 优先 `case_version`，回退 `test_version` |
| `bug_list.py` BugList “版本”列 | `test_version` | 用例版本 / 项目版本 |
| `ExecutionHistoryPage` / `RunDetailPage` / `ReportsPage` / `RunComparePage` 展示“测试版本” | 读 `test_version` | 改读 `case_version`（列名改为「用例版本」；旧记录无 `case_version` 时回退显示 `test_version`） |
| `UnitTestConfigPage.tsx:117` 里的 `tester_name` | 单独字段 | 保留（单元测试独立配置），与执行页测试人员不冲突；如需统一后续再议 |

> 注意：`test_version` 在 `TestCase`、`history_store` 表结构、导出 Excel 列中已有，**不做数据库迁移/删列**，只改“新数据写入来源”和“页面展示来源”，旧记录仍可读。

### 2.3 执行页的测试人员

- 位置：`Dashboard.tsx` 工具栏左侧上下文区（`ExecutionContextBar` 同排或紧邻），输入框「测试人员」；
- 默认值：读取 `workspace.tester_name`（上次保存值）或 localStorage；
- 修改后：随「开始执行」请求一起提交（`POST /execute` 增加 `tester_name` 字段，或保存时同步写回 `workspace.tester_name`）；执行记录/报告/BugList 使用该值；
- 工作区配置页不再出现该字段（后端 `WorkspaceConfig.tester_name` 保留，作为默认值存储）。

---

## 3. 合并后的配置页结构（单页、分组、无 Tab）

`WorkspaceConfigPage.tsx` 改为一页，内容分组（AntD `Collapse` 或 `Card` 分节，默认展开「平台配置」，其余按需展开；不再是两个 Tab）：

```
平台与工作区配置                                          [保存配置]
┌────────────────────────────────────────────────────────────────────┐
│ 一、平台配置（平台差异，换板卡/换平台时修改）                        │
│  当前生效平台 [hirain_bowneo ▾]  [+ 新建平台] [编辑] [删除] [导入/导出] │
│  平台摘要：板卡名 · 系统类型 · 通过关键字 · 产物 · 模板数            │
│  （编辑走 PlatformWizard 5 步向导：基本信息/测试范围/关键字与判定/    │
│    预期产物/生成预览；高级用户可切 JSON）                            │
├────────────────────────────────────────────────────────────────────┤
│ 二、执行与报告设置（项目不变时基本无需修改）                         │
│  ▸ 路径覆盖（远程工作路径、Nito 覆盖、图片存储/下载、cam_rotate）     │
│  ▸ 日志与报告（日志备注模式、图片渲染宽度/高度/缩放、日志上限、BugList）│
│  ▸ 输出与单元测试（输出目录、自动保存、单元测试默认目录/测试环境）     │
└────────────────────────────────────────────────────────────────────┘
```

- 顶部只有一个「保存配置」：一次保存同时提交个人/执行设置（原有 `POST /api/workspace/config`）与平台数据（`POST /api/platforms/{name}` 等，或平台 Tab 内独立保存按钮——推荐平台区有自己「保存平台」按钮，避免误改平台）；
- 平台配置区数据来自 `/api/platforms`（存储仍在 `runtime/platforms/<name>/`，零迁移），执行与报告设置仍走原 `WorkspaceConfig`（session + localStorage），**原有字段与保存逻辑不变**；
- 侧边菜单移除「平台模板」；`/platforms` 重定向 `/config/workspace`；`ProjectCreatePage` 平台选择从该页的平台列表读取，默认选中 `active_platform`；
- 页面过长时用折叠分组控制首屏长度，不做 Tab 切换。

---

## 4. 接口设计

| 接口 | 说明 |
|---|---|
| `GET/POST /api/workspace/config` | 保持路径与现有字段；新增可选 `active_platform`；`tester_name` 仍可存（默认值），`test_version` 不再由页面写入（字段保留兼容） |
| `GET/POST/DELETE /api/platforms[/{name}]` | 不变；`POST /api/platforms/{name}` 保存平台；新增 `POST /api/platforms/{name}/activate` 或在 workspace 保存时带 `active_platform` |
| `POST /api/platforms/generate`、`POST /api/platforms/generate-draft`、`GET /api/platforms/schema` | 复用平台模板向导方案 |
| `POST /api/projects/from-platform` | 不变 |
| 执行接口（`POST /execute`） | 请求新增可选 `tester_name`；run 记录写入 `tester_name` 与 `case_version`（`test_version` 列写 `case_version` 兼容旧字段） |

---

## 5. 任务清单

### P0：配置页合并 + 测试人员/版本调整

| # | 任务 | 文件 |
|---|---|---|
| 0-1 | `WorkspaceConfigPage.tsx` 改为一页分组布局：平台配置区（列表 + 生效平台 + 新建/编辑/删除 + 平台摘要，编辑接 `PlatformWizard`）+ 执行与报告设置分组（现有字段原样，仅分组折叠）；移除「测试人员」「测试版本」两个输入 | `WorkspaceConfigPage.tsx` |
| 0-2 | 执行页（`Dashboard.tsx` / `ExecutionContextBar.tsx`）增加「测试人员」输入，默认取 `workspace.tester_name`，随执行请求提交并写回默认值 | `Dashboard.tsx`、`ExecutionContextBar.tsx`、`api` 请求类型 |
| 0-3 | 后端：执行接口接收 `tester_name`；`executor_adapter` 的 `test_version` 改取会话 `case_version`；run 记录写 `case_version`（`test_version` 兼容列写 `case_version`）；`report_generator` / `bug_list` 版本优先 `case_version` | `routes.py`、`executor_adapter.py`、`history_store.py`、`report_generator.py`、`bug_list.py` |
| 0-4 | 前端展示：`ExecutionHistoryPage`、`RunDetailPage`、`ReportsPage`、`RunComparePage` 的“测试版本”列/字段改为「用例版本」并读 `case_version`（无则回退 `test_version`）；`types` 补 `case_version` | 对应页面、`types/index.ts`、`types/history.ts` |
| 0-5 | `Layout.tsx` 移除「平台模板」菜单；`App.tsx` `/platforms` 重定向 `/config/workspace`；`ProjectCreatePage` 平台列表来源与默认选中调整 | `Layout.tsx`、`App.tsx`、`ProjectCreatePage.tsx` |
| 0-6 | `WorkspaceConfig` 新增 `active_platform`；`workspaceStorage.ts` 合并默认值兼容旧 localStorage | `types/index.ts`、`workspaceStorage.ts`、后端 model |

### P1：体验增强

| # | 任务 | 说明 |
|---|---|---|
| 1-1 | 「从当前项目另存为平台配置」「重新套用当前平台配置」（需确认影响） | `platform_template_gen.py`、项目页 |
| 1-2 | 平台配置导入/导出 JSON 文件，团队分发 | `platform_routes.py` |
| 1-3 | 平台摘要/待实测字段提示；平台配置区与执行设置的保存按钮分开并分别提示成功 | `WorkspaceConfigPage.tsx` |

### P2：测试与回归

| # | 任务 | 验收 |
|---|---|---|
| 2-1 | 后端测试：执行接口带 `tester_name` 写入 run 与报告；`test_version` 取 `case_version`；旧 run 无 `case_version` 时展示回退 `test_version`；`/api/platforms` 与 `/api/workspace/config` 兼容 | pytest |
| 2-2 | 前端回归：原有工作区配置字段（路径覆盖、日志图片、输出目录等）保存/加载/localStorage 恢复不变；`npm run build` | 通过 |
| 2-3 | 手工验收（见 §6） | 通过 |

---

## 6. 验收清单（用户视角）

1. 打开「配置 → 工作区配置」，是一页分组布局（无 Tab）：顶部平台配置区（当前生效平台 + 平台列表 + 新建/编辑/删除，向导表单非 JSON），下面折叠分组为路径覆盖 / 日志与报告 / 输出与单元测试；
2. 页面里不再有「测试人员」「测试版本」两个输入；
3. 软件测试执行页工具栏有「测试人员」输入框，默认带出上次值；执行完成后执行记录、报告、BugList 显示该测试人员；
4. 执行记录/报告/对比页的“版本”显示用例版本（如 `V5.0`），不再要求手填测试版本；旧记录仍能正常显示；
5. 侧边配置菜单没有独立「平台模板」；访问 `/platforms` 跳到工作区配置；新建项目页可选平台与当前生效平台一致；
6. 其余工作区配置字段保存/恢复行为与改造前一致。
