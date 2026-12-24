# 工具优化方案（第一批）：dry-run 扩展 / 回归对比摘要 / 用例生成质量 / 全局任务中心 / 破坏性操作确认

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 工具优化方案第一批（5 项） |
| 适用工程 | `test_runner_web`（FastAPI 后端 + React/AntD 前端） |
| 创建日期 | 2026-12-21 |
| 状态 | 方案一 P0 已实施（2026-12-23），其余待实施 |
| 相关代码 | `backend/app/core/dry_run.py`、`backend/app/api/routes.py`、`backend/app/core/history_store.py`、`backend/app/api/casegen_routes.py`、`backend/app/api/aspice_routes.py`、`backend/app/core/req_generator.py`、`backend/app/core/arch_generator*.py`、`frontend/src/pages/Dashboard.tsx`、`frontend/src/pages/RunComparePage.tsx`、`frontend/src/pages/workbench/WorkbenchPage.tsx`、`frontend/src/stores/useStore.ts`、`frontend/src/hooks/useWebSocket.ts`、`frontend/src/components/CleanupDrawer.tsx`、`frontend/src/pages/projects/ProjectWorkspacePage.tsx`、`frontend/src/pages/projects/ProjectListPage.tsx` |

本文档共 5 个独立子方案，可分别排期实施：

1. dry-run 覆盖扩大
2. 回归对比自动摘要
3. 用例生成质量提升
4. 全局任务中心
5. 破坏性操作统一确认与影响范围提示

---

# 方案一：dry-run 覆盖扩大

## 1.1 现状

- 入口：`POST /api/execute/dry-run`（`backend/app/api/routes.py:5829`），请求 `DryRunRequest { case_ids, project_id, profile, board }`；前端 `Dashboard.tsx` 的 `handleDryRun`（约 :354 / :960）。
- 单条执行：`_dry_run_one(case, parser, profile, board, board_name)`（`routes.py:5757`），目前依次做：
  1. `unresolved_check.check_unresolved(payload)` → 未完成用例标 `Unresolved`；
  2. `hardware_match.check_hardware_match(payload, board)` → 标 `hardware_match` / 原因；
  3. `dry_run.extract_expected_keywords(expected_result)` → 抽关键字；
  4. `dry_run.synthesize_output` 造模拟输出；
  5. `parser.parse(expected_result)` + `parser.match(criteria, simulated, 0)` → Pass/Fail/Review；
  6. `ExcelHandler.export_status` 映射导出状态。
- 汇总：`dry_run.build_contract_report`（`dry_run.py:98`）只统计 `auto / unresolved / hw_mismatch`，`problems` 仅两条（无结果、auto=0）。行结构 `{case_key, case_id, bucket, status, hardware_match, reason, keywords, simulated_output, export_status, confidence}`。
- 未覆盖的检查：
  - 用例步骤能否真正生成下发命令（步骤解析/命令生成链路）；
  - 步骤/预期/前置条件中的参数占位符是否都能解析（是否有未替换的 `{param}`、变量、缺失字段）；
  - 依赖的板端文件/路径是否存在（步骤里引用的脚本、配置、文件路径、镜像等）；
  - 报告只给“auto/unresolved/hw_mismatch”三个桶，无法区分“能执行但有风险”。

## 1.2 目标

在不改执行器、保持只读（不写会话状态、不落执行记录）的前提下，把 dry-run 从“判定链契约检查”升级为“**执行前可执行性预检**”：

- 新增三类检查：命令生成检查、参数占位符检查、板端文件依赖检查；
- 报告按“阻断项 / 警告项 / 通过项”分级，前端可展开每条用例的明细；
- 提供 `blocking` 布尔值与“仅看问题用例”筛选，作为“开始执行”前的自动预检依据（后续可接入预检弹窗）。

## 1.3 设计

### 1.3.1 新增检查项（每项独立、异常不打断整份报告）

| 检查项 | 键 | 实现位置 | 判定 | 分级 |
|---|---|---|---|---|
| 命令生成 | `command` | 复用现有“查看执行命令”的生成逻辑（`Dashboard.tsx` 预览命令对应的后端生成函数；后端抽出 `build_case_command(case, ...)` 或在 `dry_run.py` 调同一函数） | 能生成非空命令且不含未解析变量 → `ok`；步骤为空/无法生成 → `missing`；生成抛异常 → `error` | 失败为 **blocking** |
| 参数占位符 | `params` | `dry_run.check_placeholders(case, profile)`：扫描 `test_steps` / `expected_result` / `prerequisites`，识别 `{xxx}`、`${xxx}`、`<xxx>` 模板占位符 | 列出未解析占位符清单；全部可解析（在 profile 参数表/用例字段中找到）→ `ok`；存在未解析 → `unresolved_placeholders: [...]` | 存在未解析为 **blocking**（若执行器遇到会直接 Unresolved 则归入 `Unresolved` 原因） |
| 板端文件依赖 | `board_files` | `dry_run.check_board_files(case, board, project_id)`：从步骤/前置条件中提取路径（`/xxx/yyy`、带扩展名文件名、`adb push`/`cp`/`cat`/`sh` 后的路径）；数据来源 ① `board` profile 的目录清单/能力声明（如有），② 项目 `engineering_src` 扫描索引中的文件名，③ 可选：通过已有 SSH 连接（已连接时）执行只读 `test -e` 探测 | 能确认存在 → `ok`；明确不存在 → `missing_files: [...]`；无法确认（无数据源/未连板）→ `unknown` | `missing_files` 非空为 **warning**（可配置为 blocking）；`unknown` 仅提示 |

> 说明：dry-run 原则仍是“不连板也能跑”。板端文件检查默认走离线数据源（engineering 扫描索引 / board profile 声明），仅在 `sshStatus.connected` 且请求带 `probe_board=true` 时才做实时 `test -e` 探测，探测超时不影响其它检查。

### 1.3.2 行结果扩展

`_dry_run_one` 返回行增加：

```json
{
  "checks": {
    "command": { "level": "ok|warning|blocking", "message": "", "command_preview": "..." },
    "params":  { "level": "ok|blocking", "unresolved": ["{ip}", "${timeout}"], "message": "" },
    "board_files": { "level": "ok|warning|unknown", "missing": ["/usr/bin/xxx"], "unknown": ["xxx.sh"], "message": "" }
  },
  "blocking": false,
  "warnings": []
}
```

`bucket` 口径扩展：保留 `auto / unresolved / hw_mismatch`，新增 `precheck_failed`（阻断项非空但未到 Unresolved 的用例）。

### 1.3.3 汇总报告扩展

`build_contract_report` 增加返回：

```json
{
  "total": 10, "auto": 7, "unresolved": 1, "hw_mismatch": 1, "precheck_failed": 1,
  "blocking": 2, "warnings": 3,
  "ok": false,
  "problems": ["2 条用例存在阻断项（命令无法生成/占位符未解析）", "3 条用例有警告（板端文件未确认）"],
  "summary": { "command_fail": 0, "placeholder_fail": 1, "missing_files": 2 },
  "rows": [ { "...原有字段", "checks": {...}, "blocking": false, "warnings": [...] } ]
}
```

- `ok = (blocking == 0) && 原有 problems 为空`；
- `problems` 由阻断/警告统计自动生成，保留原文案兼容；
- 旧字段（`total/auto/unresolved/hw_mismatch/rows/profile/board/keyword_threshold`）全部保留，前端旧渲染不受影响。

### 1.3.4 前端（`Dashboard.tsx` `handleDryRun`）

- 结果提示改为：`dry-run 通过：X 条可自动判定` / `dry-run 发现 N 个阻断项、M 个警告`；
- 若存在阻断项，在现有结果展示（弹窗/消息）中增加“问题用例列表”，每条展示 `checks` 中非 ok 的项与消息；提供“仅看问题”开关；
- 可选：将 dry-run 作为“开始执行”前的自动预检（P1）：点击开始执行时先跑 dry-run，若 `blocking > 0` 弹确认“仍有 N 个阻断项，是否仍要执行？”（默认阻止）。

## 1.4 任务清单

| 阶段 | 任务 | 文件 |
|---|---|---|
| P0 | `dry_run.py` 新增 `check_placeholders`、`check_command`（或调用现有命令生成函数）、`check_board_files`（离线数据源）；`build_contract_report` 增加分级字段与 `precheck_failed` 桶，保留旧字段 | `backend/app/core/dry_run.py` |
| P0 | `_dry_run_one` 接入三项检查并写入 `checks/blocking/warnings`；`dry_run_execution` 透传 `probe_board`（默认 false） | `backend/app/api/routes.py` |
| P0 | 前端 `handleDryRun` 展示阻断/警告数量与问题用例明细、仅看问题筛选 | `frontend/src/pages/Dashboard.tsx` |
| P1 | 开始执行前自动预检（开关可配置；阻断项弹确认） | `Dashboard.tsx`、`routes.py` |
| P1 | 板端文件实时探测（`probe_board=true` + SSH 已连接，只读 `test -e`，带超时） | `routes.py` / `dry_run.py` |
| P2 | 新增 `backend/tests/test_dry_run_precheck.py`：占位符识别（`{ip}`/`${x}`/`<y>`）、命令生成失败、缺失文件、旧字段兼容、异常不中断报告；前端 `npm run build` | 测试 |

## 1.5 验收

1. 对含未解析占位符的用例 dry-run → `blocking: true`，`checks.params.unresolved` 列出占位符，`bucket = precheck_failed`；
2. 对步骤为空/无法生成命令的用例 → `checks.command.level = blocking`；
3. 步骤引用不存在的板端文件 → `checks.board_files.missing` 非空，级别 warning（配置为严格时为 blocking）；
4. 原有用例结果（Pass/Fail/Review/Unresolved/HwMismatch）与旧响应字段完全不变；
5. 无阻断时 `ok: true`；有阻断时 `ok: false` 且 `problems` 给出数量；
6. 前端展示问题用例明细且可筛选。

---

# 方案二：回归对比自动摘要

## 2.1 现状

- 执行记录：`history_store`（`backend/app/core/history_store.py`）保存每次 run；`compare_runs(run1, run2)`（:244）返回 `{diffs: [{case_key, status_1, status_2, direction: unchanged/improved/regressed/different, ...}], improved, regressed, ...}`，`_is_improved` / `_is_regressed` 定义在 :313/:318。
- 接口：`GET /api/runs/compare?run1=&run2=`（`routes.py:4619`）。
- 前端：`RunComparePage.tsx` 通过 `compareRuns(run1, run2)` 展示对比，筛选 `all / changed / regressed / improved`。
- 执行记录里已带用例版本（`case_version`）与项目信息；阶段版本管理方案（`stage_version_management_plan.md`）落地后，执行记录可关联阶段版本。
- 缺失：执行完成后没有自动“与上一版本对比”的摘要，需要人工去 RunCompare 选两条记录。

## 2.2 目标

- 每次执行完成后自动找到“上一可比执行记录”（同项目、同用例版本或同阶段版本的上一次 run），生成回归对比摘要并挂到本次 run 上；
- 摘要包含：新增失败、已修复、结果翻转（Pass↔Fail、Pass↔Review 等）、新增/删除用例、总计变化；
- 在执行结果页、执行记录列表、执行详情页直接展示摘要并可一键跳转 `RunComparePage`；
- 摘要与用例版本、阶段版本关联展示。

## 2.3 设计

### 2.3.1 基线选择规则（后端 `history_store.find_baseline_run(run)`）

按优先级取最近一条“可比”的历史 run（排除当前 run、状态为 running 的）：

1. 同 `project_id` 且同 `case_version` 且同阶段版本（若存在 `stage_version` 字段）的最近一次已完成 run；
2. 同 `project_id` 且同 `case_version` 的最近一次已完成 run；
3. 同 `project_id` 的最近一次已完成 run；
4. 都没有 → `baseline = null`，摘要标记 `no_baseline`。

允许用户手动改选基线（P1：`POST /api/runs/{run_id}/regression-baseline` 覆盖 `baseline_run_id`）。

### 2.3.2 摘要结构（`history_store.build_regression_summary(run, baseline)`）

```json
{
  "run_id": "…",
  "baseline_run_id": "…",
  "baseline_selection": "same_case_version|same_project|manual|none",
  "case_version": "v2",
  "baseline_case_version": "v1",
  "stage_version": { "swe2": "V1.0", "swe3": "V1.1" },
  "baseline_stage_version": { "swe2": "V1.0", "swe3": "V1.0" },
  "counts": {
    "total": 50, "baseline_total": 48,
    "new_failures": 3, "fixed": 2, "flipped": 1, "regressed": 3, "improved": 2,
    "new_cases": 2, "removed_cases": 0, "unchanged": 40
  },
  "items": {
    "new_failures": [ { "case_key": "TC_001", "case_id": "1", "description": "…", "baseline_status": "Pass", "current_status": "Fail" } ],
    "fixed": [ { "case_key": "TC_002", "baseline_status": "Fail", "current_status": "Pass" } ],
    "flipped": [ { "case_key": "TC_003", "baseline_status": "Pass", "current_status": "Review" } ],
    "new_cases": [ "TC_101" ],
    "removed_cases": []
  },
  "generated_at": "2026-12-21 10:00:00"
}
```

口径定义：
- `new_failures`：基线非 Fail/NT/BLOCK 且本次为 Fail；
- `fixed`：基线为 Fail 且本次为 Pass；
- `flipped`：方向为 `different`（如 Pass↔Review、Fail↔Review、NT↔Pass 等非 improved/regressed/unchanged）；
- `regressed` / `improved` 复用现有 `_is_regressed` / `_is_improved`；
- `new_cases` / `removed_cases`：按 `case_key` 集合差。

### 2.3.3 生成时机与存储

- 在 run 落盘完成（状态变为 completed/failed/stopped）的位置调用 `build_regression_summary` 并把结果写入 `runs/<run_id>/regression.json`（或 run 元数据 `regression_summary` 字段，二者取一：建议独立文件避免列表接口变大，详情接口按需合并返回）；
- 读取接口：`GET /api/runs/{run_id}/regression`（无摘要时即时计算并缓存）；
- 手动重算：`POST /api/runs/{run_id}/regression/recompute`（P1）。

### 2.3.4 前端

- `RunDetailPage.tsx` / 执行完成后的结果区域：新增「回归对比」卡片，展示 counts 徽标（新增失败红色、已修复绿色、结果翻转橙色、新增/删除用例灰色）+ 前 N 条明细 + 「查看完整对比」按钮 → `navigate('/records/compare?run1=<baseline>&run2=<run>')`；`no_baseline` 时显示“暂无历史基线”。
- `ExecutionHistoryPage.tsx` 列表列：新增“回归”列（如 `新增失败 3 / 修复 2` 或 `—`），点击进入对比。
- `RunComparePage.tsx`：在顶部统计增加“新增失败 / 已修复 / 结果翻转”三个口径（复用摘要接口或从 diffs 计算），并显示两边的用例版本/阶段版本 Tag。
- 执行完成后的 WebSocket 事件（若已有完成事件）可携带 `regression_summary` 摘要，用于 Toast：“本次回归：新增失败 3，修复 2”。

## 2.4 任务清单

| 阶段 | 任务 | 文件 |
|---|---|---|
| P0 | `history_store.find_baseline_run`、`build_regression_summary`；run 完成落盘处写入 `regression.json`；接口 `GET /api/runs/{run_id}/regression`、`POST .../recompute`；`compare_runs` 返回体增加 `summary` 字段（可选） | `backend/app/core/history_store.py`、`backend/app/api/routes.py` |
| P0 | 执行记录带上 `case_version` 与阶段版本引用（若 `stage_versions` 存在，记录当前各阶段 active 版本到 run 元数据） | `history_store.py` / 执行路由 |
| P0 | 前端：`RunDetailPage` 回归卡片、`ExecutionHistoryPage` 回归列、`RunComparePage` 顶部口径与版本 Tag | `frontend/src/pages/RunDetailPage.tsx`、`ExecutionHistoryPage.tsx`、`RunComparePage.tsx`、`api/historyApi.ts`、`types/history.ts` |
| P1 | 手动改选基线（`regression-baseline` 接口 + 下拉选择历史 run）；执行完成 Toast 摘要 | 同上 |
| P2 | 测试：无基线返回 `no_baseline`；同版本优先；新增失败/修复/翻转/新增用例/删除用例各构造一条；基线为 running 时跳过；`npm run build` | `backend/tests/test_regression_summary.py` |

## 2.5 验收

1. 连续执行两次同一用例版本：第二次完成自动生成摘要，`baseline_selection = same_case_version`；
2. 人为把一条 Pass 改成 Fail 后重跑 → `new_failures` 含该用例；把 Fail 改成 Pass → `fixed` 含该用例；Pass→Review → `flipped`；
3. 执行记录列表显示回归摘要，点开可跳 `RunComparePage` 且 `run1=baseline, run2=current`；
4. 首次执行无历史基线 → 摘要 `baseline_run_id = null`，前端显示“暂无历史基线”；
5. 摘要中带用例版本与阶段版本信息；
6. 既有 `GET /api/runs/compare` 响应字段保持兼容。

---

# 方案三：用例生成质量提升

## 3.1 现状

- 用例生成相关后端：`backend/app/api/casegen_routes.py`（`/export-cases` 等）、`aspice_routes.py` 的 `/projects/{id}/swe2/generate`（:911）、`/swe3/generate`（:1423）、`/swe3/ai/augment`（:2339）；生成器 `req_generator.py`、`arch_generator.py`、`arch_generator_swe3*.py`。
- 需求/设计数据在 `project.json` 的 `aspice.swe1/swe2/swe3`；追溯关系由 `link_store` 维护；已有 `stage_status` 统计。
- 缺失：生成用例时未把 SWE.1 需求、SWE.2 架构、SWE.3 详设与已有用例做系统性对照；没有需求覆盖率与未覆盖需求清单；生成的用例没有“可执行性”评分。

## 3.2 目标

1. 生成测试用例（SWE.6 用例集）时，以 SWE.1 需求条目为输入清单，结合 SWE.2 架构（组件/接口）、SWE.3 详设（模块/函数/性能/安全要求）以及已有用例（当前版本 + 其它版本）做**去重与覆盖映射**；
2. 输出**需求覆盖率**和**未覆盖需求列表**，并给出“为未覆盖需求生成用例”的建议/一键补生成；
3. 每条生成的用例给出**可执行性评分**（0–100 或 A/B/C 级）与原因：步骤是否可程序化、参数是否明确、预期结果是否可判定；
4. 低分用例在生成结果中标黄，支持“仅看低分/仅看未覆盖需求生成的用例”。

## 3.3 设计

### 3.3.1 需求清单提取（`backend/app/core/case_quality.py` 新增）

- 从 `aspice.swe1` 提取需求条目：`requirements` 列表（按现有字段 `req_id`/`id`、`title`/`name`、`description`、`priority` 等；实现时以实际 `req_generator` 的字段名为准），得到 `[{req_id, title, text}]`；
- 从 `aspice.swe2` 提取组件/接口条目，`aspice.swe3` 提取模块/函数/性能/安全条目，作为上下文与覆盖目标；
- 已有用例来源：`creator_store.load_test_cases(project_id)`（当前 active 版本）及各版本 `test_cases/<version>/cases.json` 的 `case_key` / `description` / `test_steps` / `expected_result` / 关联的需求 ID 字段（若用例表有“关联需求/追溯”列，使用之）。

### 3.3.2 生成流程改造

在现有生成流程中增加“上下文组装”和“生成后校验”两步：

1. **上下文组装**：把需求清单、架构/详设摘要、已有用例摘要（case_key + description + 关联需求）拼入生成 prompt / 规则生成输入；
2. **生成**：沿用现有 LLM/规则生成逻辑产出用例；
3. **去重校验**：新用例与已有用例做归一化文本相似度比较（标题/步骤/预期；简单可用 token Jaccard 或编辑距离阈值，例如相似度 ≥ 0.85 判为重复），重复项标 `duplicate_of: case_key`，默认不写入，可让用户选择保留/合并；
4. **需求覆盖映射**：每条新用例根据关联需求字段或文本匹配映射到 `req_id` 集合；计算：
   - `coverage.covered_req_ids`、`uncovered_req_ids`、`coverage_rate = covered / total`；
   - `uncovered` 列表带需求标题/描述，供“补生成”按钮调用（带 `req_ids` 过滤重新生成）；
5. **可执行性评分**（规则打分，0–100，可叠加 LLM 评分作为 P1）：
   - 步骤可程序化（是否含明确操作动词/命令/参数，是否含“人工判断/视情况/等等”等模糊词）：0–40；
   - 参数明确（无未解析占位符、数值/路径/接口明确）：0–30；
   - 预期结果可判定（含可观测关键字/阈值，非“正常/OK”类模糊描述）：0–30；
   - 输出 `executability: { score, level: "high|medium|low", reasons: ["步骤含模糊描述", "预期结果无判定关键字"] }`。

### 3.3.3 接口扩展

- 生成接口（`/api/cases/generate` 或现有 `save_generated_cases` 上游的生成接口，实施时以实际路由为准）响应增加：

```json
{
  "cases": [ { "...原有字段", "req_ids": ["R-001"], "duplicate_of": "", "executability": { "score": 82, "level": "high", "reasons": [] } } ],
  "quality": {
    "total_generated": 12, "duplicates": 1,
    "coverage": { "total_reqs": 20, "covered": 16, "rate": 0.8, "uncovered": [ { "req_id": "R-018", "title": "…" } ] },
    "low_executability": [ { "case_key": "TC_105", "score": 45, "reasons": ["预期结果无判定关键字"] } ]
  }
}
```

- 新增 `GET /api/projects/{project_id}/case-coverage`（查看当前 active 用例版本的需求覆盖情况，供项目页展示）；
- 新增 `POST /api/projects/{project_id}/cases/generate-from-reqs`（body `{ req_ids: [...] }`，针对未覆盖需求补生成，可选 P1）。

### 3.3.4 前端（`pages/casegen/CaseGenPage.tsx` 及生成结果区）

- 生成结果顶部加“质量概览”条：需求覆盖率（Progress + 百分比）、重复数、低可执行性数；
- 用例表格新增列：`关联需求`（Tag）、`可执行性`（分数 + 颜色，Tooltip 展示 reasons）、重复行标灰并显示 `与 TC_xxx 重复`；
- 未覆盖需求面板：列出未覆盖需求，提供“为这些需求补生成”按钮；
- 生成结果保存/导出前提示重复项处理方式（跳过/保留）。

## 3.4 任务清单

| 阶段 | 任务 | 文件 |
|---|---|---|
| P0 | 新增 `backend/app/core/case_quality.py`：需求提取、已有用例归一化与去重、覆盖映射、可执行性规则评分 | 新文件 |
| P0 | 生成流程接入上下文组装 + 去重 + 评分 + 覆盖统计，响应增加 `quality` 与每条用例的 `req_ids/duplicate_of/executability` | 生成路由（`casegen_routes.py` / `routes.py` 中实际生成接口） |
| P0 | 新增 `GET /api/projects/{project_id}/case-coverage` | `routes.py` 或 `aspice_routes.py` |
| P0 | 前端生成结果质量概览、可执行性列、重复提示、未覆盖需求面板 | `frontend/src/pages/casegen/CaseGenPage.tsx`（及相关结果组件/类型） |
| P1 | 未覆盖需求一键补生成 `generate-from-reqs`；LLM 辅助评分；重复项合并操作 | 同上 |
| P2 | 测试：去重阈值、覆盖计算、评分各维度、空需求/空用例边界；`npm run build` | `backend/tests/test_case_quality.py` |

## 3.5 验收

1. 项目有 SWE.1 需求时生成用例，响应 `quality.coverage` 给出覆盖率与未覆盖需求清单；
2. 新生成用例与已有用例高度相似时被标记 `duplicate_of` 且默认不重复写入；
3. 每条用例有 `executability.score/level/reasons`，含模糊步骤/无判定关键字的用例得分明显偏低；
4. 前端展示覆盖率、低分用例、重复项、未覆盖需求，并可按未覆盖需求补生成；
5. 生成接口原有字段保持兼容。

---

# 方案四：全局任务中心

## 4.1 现状

- 耗时操作分散在各页面：执行（`useStore.progress` / WebSocket `/ws?session_id=`）、AI 解析步骤（`useStore.aiParseProgress`，`Dashboard.tsx:2298+` 内联进度条）、生成摘要报告（`generatingSummaryReport`）、AI 批量分析（`aiBatchAnalyzing`）、下载/导出用例（`exportingCases`）、报告生成（`/reports/generate*`）等。
- 状态只存在当前页面组件/单页 store 里，离开页面后进度不可见；没有统一的任务列表与完成通知。

## 4.2 目标

- 所有耗时操作统一为一个「任务中心」：后端登记任务（id、类型、标题、进度、状态、结果、错误），前端在顶栏/悬浮按钮展示进行中数量，点开面板查看全部任务进度；离开页面后仍可看到进度与完成通知（Toast/Notification）。
- 第一版覆盖：用例执行（复用现有执行进度）、AI 步骤解析、生成摘要报告、AI 批量分析、报告生成、用例导出、文件清理（可选）。

## 4.3 设计

### 4.3.1 后端任务登记（新增 `backend/app/core/task_store.py` + `backend/app/api/task_routes.py`）

- 任务记录：`runtime/tasks/<task_id>.json`（或内存 + 落盘轻量索引 `runtime/tasks/index.json`），结构：

```json
{
  "task_id": "uuid",
  "kind": "execute|ai_parse|summary_report|ai_batch|report_generate|case_export|cleanup",
  "title": "执行用例（项目 benz / V5.0）",
  "project_id": "…",
  "status": "pending|running|success|failed|cancelled",
  "progress": { "current": 3, "total": 10, "percent": 30, "message": "解析步骤 3/10" },
  "created_at": "…", "updated_at": "…", "finished_at": "",
  "result": { "ref_id": "run_id / report_id / 文件下载地址", "summary": "…" },
  "error": ""
}
```

- 接口：
  - `GET /api/tasks?status=active|all&limit=50` → 任务列表；
  - `GET /api/tasks/{task_id}` → 单任务；
  - `POST /api/tasks/{task_id}/cancel` → 请求取消（对支持取消的任务，如 AI 解析）；
  - `DELETE /api/tasks/{task_id}` → 清除已结束任务记录；
  - 进度更新通过现有 WebSocket 广播事件 `{type: "task_update", task: {...}}`（`useWebSocket.ts` 已连 `/ws?session_id=`，扩展消息处理即可）。
- 各耗时操作在开始/每步/结束时调用 `task_store.create/update/finish`；同步保留原有接口返回与现有 `progress` / `aiParseProgress` 字段（兼容），任务中心是额外一层。

### 4.3.2 前端任务中心

- 新增 `frontend/src/stores/useTaskStore.ts`（或并入 `useStore`）：`tasks: Task[]`，WebSocket `task_update` 事件 upsert；初始化时 `GET /api/tasks?status=active` 拉取进行中任务；`localStorage` 缓存最近完成通知去重（避免刷新后重复弹 Toast）。
- 新增 `frontend/src/components/TaskCenter.tsx`：
  - 顶栏（`Layout.tsx` 右侧，SSH 状态旁）放一个 `Badge` 图标按钮（`SyncOutlined` / `UnorderedListOutlined`），显示进行中数量；点击弹出 `Popover`/`Drawer`；
  - 列表项：任务类型图标 + 标题 + 状态 Tag + 进度条（running 时）+ 耗时 + 操作（取消/查看结果/重试/清除）；
  - 任务完成/失败时用 `notification` 提示（“AI 步骤解析完成：成功 20，失败 1” + “查看”按钮跳转对应页面/记录）；
  - 状态从 running → success/failed 时触发通知，页面刷新后不重复通知（记录已通知的 task_id 到 localStorage）。
- 各页面把本地 `generatingSummaryReport`、`aiBatchAnalyzing`、`exportingCases` 等状态改为同时由任务中心驱动（保留按钮 loading 以兼容现有交互）。

### 4.3.3 执行任务

- 执行本身已有 WebSocket 进度（`useStore.progress`）与 run 记录；第一版只需在执行开始/结束时登记一个 `kind=execute` 任务（`ref_id=run_id`），进度直接映射现有 `progress` 事件，不重复造轮子。

## 4.4 任务清单

| 阶段 | 任务 | 文件 |
|---|---|---|
| P0 | 新增 `task_store.py`（create/update/finish/list/get/cancel/cleanup 过期任务）与 `task_routes.py` 接口；注册路由 | 新文件、`backend/app/main.py` |
| P0 | WebSocket 广播 `task_update` 事件；在 AI 步骤解析（`/ai/parse-steps-batch`）、生成摘要报告（`/reports/generate-summary`）、AI 批量分析（`/ai/analyze-all`）、报告生成（`/reports/generate*`）、用例导出接入任务登记 | `routes.py`、WebSocket 管理模块 |
| P0 | 前端 `useTaskStore` + `TaskCenter` 组件 + `Layout.tsx` 顶栏入口 + WebSocket 事件处理 + 完成通知 | 新文件、`Layout.tsx`、`useWebSocket.ts` |
| P1 | 任务取消（AI 解析/AI 批量分析支持中途取消）、失败重试、任务历史清理策略（如保留最近 100 条/7 天） | `task_store.py`、`TaskCenter.tsx` |
| P1 | 执行任务接入（`kind=execute`）与“查看结果”跳转 run 详情 | 执行路由、`TaskCenter.tsx` |
| P2 | 测试：任务创建/更新/完成/失败、过期清理、WebSocket 事件；`npm run build` | `backend/tests/test_task_store.py` |

## 4.5 验收

1. 触发 AI 步骤解析后离开执行页，顶栏任务图标显示进行中数量；回到任意页面仍能看到进度并最终收到完成通知；
2. 生成摘要报告、AI 批量分析、报告生成、导出用例完成后均出现在任务中心，带结果跳转；
3. 刷新页面后进行中任务仍可见（后端有记录），已完成通知不重复弹出；
4. 原有页面内进度条/按钮 loading 行为不受影响；
5. 任务接口对不存在的 task_id 返回 404，任务文件损坏时列表跳过不崩。

---

# 方案五：破坏性操作统一确认与影响范围提示

## 5.1 现状

- 各破坏性操作确认方式不统一、提示信息简单：
  - `ProjectListPage.tsx:205`：删除项目 `Popconfirm title="删除此项目及其全部数据？"`，未显示数据量；
  - `CleanupDrawer.tsx:167`：立即清理为 `Popconfirm`，未汇总“将删除 N 个文件 / 释放 X MB”；
  - `ProjectWorkspacePage.tsx:452`：`Modal.confirm` 局部使用；
  - 阶段版本删除/覆盖（见 `stage_version_management_plan.md`）：覆盖弹窗已有版本信息，删除尚无统一影响提示；
  - SWE.6 用例版本删除（`DELETE /api/projects/{id}/case-versions/{version}`）只提示版本名；
  - 工程上传覆盖、文件推送覆盖等也缺影响说明。

## 5.2 目标

- 建立统一的「破坏性操作确认」规范与公共组件/工具：
  - 所有删除/覆盖/清理操作必须二次确认；
  - 确认框展示**影响范围**：将删除/覆盖的对象数量、占用大小（可释放空间）、是否被引用/被哪些记录引用、是否可恢复（备份/撤销）；
  - 危险按钮统一红色 danger，确认按钮文案明确动词（如“删除 12 个文件”“覆盖版本 V1.0”）；
  - 后端提供影响预估接口（dry-run preview），前端确认框数据来自后端而不是本地猜测。

## 5.3 设计

### 5.3.1 公共前端工具 `frontend/src/utils/confirmDanger.tsx`

```ts
export interface DangerImpactItem { label: string; value: string; danger?: boolean }
export interface DangerConfirmOptions {
  title: string
  actionText: string            // 确认按钮文案
  impacts: DangerImpactItem[]   // 影响范围列表
  warnings?: string[]           // 额外警告（不可恢复/被引用）
  requireTyping?: string        // 可选：输入对象名确认（高破坏操作）
  onConfirm: () => Promise<void> | void
}
export function confirmDanger(opts: DangerConfirmOptions): void
```

- 内部用 `Modal.confirm` 渲染统一布局：标题 + 影响范围表格 + 警告 Alert + 取消/危险按钮（`okButtonProps: { danger: true }`），确认时自动 loading、失败展示错误。

### 5.3.2 各操作的影响预估接口

| 操作 | 现有接口 | 新增/扩展预估接口 | 返回影响 |
|---|---|---|---|
| 删除项目 | `DELETE /api/projects/{id}` | `GET /api/projects/{id}/delete-impact` | 阶段数、用例版本数/用例数、执行记录数、报告数、占用大小（`runtime/creator_projects/<id>` 递归统计）、是否可恢复（无） |
| 清理文件 | `runCleanupNow`（`api/axios.ts`） | 扩展 `GET /api/cleanup/stats` 或新增 `GET /api/cleanup/impact` | 将删除文件数、释放字节数、按类别（上传文件/日志/导出/临时）明细 |
| 删除 SWE.6 用例版本 | `DELETE /api/projects/{id}/case-versions/{version}` | `GET /api/projects/{id}/case-versions/{version}/delete-impact` | 用例数、版本目录大小、被多少执行记录引用（`case_version`） |
| 删除阶段版本 | `DELETE /api/projects/{id}/stages/{stage}/versions/{name}`（新方案） | `GET .../versions/{name}/delete-impact` | 快照大小、是否 active、被引用执行记录数、是否有历史备份 |
| 覆盖阶段版本 | `POST .../versions`（409 已返回版本摘要） | 409 响应补充 `referenced_runs`、旧快照大小（已有）、是否保留备份 | 前端 409 弹窗改用统一 `confirmDanger` |
| 工程上传覆盖 | 现有 engineering 上传接口 | 返回被替换文件数/大小（已有统计） | 在确认框中展示 |
| 删除 AI/平台 profile 等 | 现有删除接口 | 影响较小，保持简单 Popconfirm 或统一组件 | — |

- 后端新增辅助 `creator_store.project_delete_impact(project_id)`、`history_store.count_runs_by_case_version(project_id, version)`、`cleanup.estimate_impact()` 等纯只读函数；统计大小用 `os.walk` 累加，设上限避免大目录阻塞（如超过 5 万文件只给近似值）。

### 5.3.3 各页面改造

- `ProjectListPage.tsx`：删除项目前先 `GET delete-impact`，`confirmDanger` 展示数量与大小，确认文案“删除项目及全部数据”；
- `CleanupDrawer.tsx`（及 `CleanupConfigPage.tsx`）：清理前展示“将删除 N 个文件，释放 X MB”及分类明细，确认文案“清理 N 个文件”；
- `ProjectWorkspacePage.tsx`：SWE.6 版本删除、阶段版本删除/覆盖、工程上传覆盖统一改用 `confirmDanger`；
- 规范：以后新增破坏性操作必须调用 `confirmDanger`，代码评审检查项。

## 5.4 任务清单

| 阶段 | 任务 | 文件 |
|---|---|---|
| P0 | 新增 `confirmDanger` 公共组件；统一确认框样式与交互 | 新 `frontend/src/utils/confirmDanger.tsx` |
| P0 | 后端影响预估：`GET /api/projects/{id}/delete-impact`、清理影响、用例版本删除影响、阶段版本删除影响；对应只读统计函数 | `routes.py`、`creator_store.py`、`history_store.py`、清理模块 |
| P0 | 改造 `ProjectListPage`、`CleanupDrawer`、`ProjectWorkspacePage`（含阶段版本删除/覆盖、SWE.6 版本删除）使用统一确认与影响数据 | 前端页面 |
| P1 | 工程上传覆盖、文件推送覆盖等其余破坏性操作接入；高破坏操作（删除项目）增加输入项目名确认开关 | 前端页面 |
| P2 | 测试：各影响接口返回结构、空项目/空目录、权限/不存在 404；前端 `npm run build` | `backend/tests/test_delete_impact.py` |

## 5.5 验收

1. 删除项目弹窗显示：阶段数、用例版本数、执行记录数、报告数、占用大小，确认按钮为危险红色且文案明确；
2. 清理文件弹窗显示“将删除 N 个文件，释放 X MB”及分类明细；
3. 删除 SWE.6 用例版本 / 阶段版本显示用例数、大小、引用执行记录数；active 版本仍按规则不可删；
4. 覆盖阶段版本复用统一弹窗，显示旧版本信息、引用数与“旧内容将备份”提示；
5. 所有破坏性操作取消后无任何改动；确认后才发请求；
6. 前端构建与后端测试通过。

---

# 实施优先级建议

| 顺序 | 方案 | 理由 |
|---|---|---|
| 1 | 方案五 破坏性操作确认 | 改动小、风险低、直接提升安全感 |
| 2 | 方案一 dry-run 覆盖扩大 | 复用现有 dry-run 框架，减少执行失败返工 |
| 3 | 方案二 回归对比自动摘要 | 依赖现有 compare_runs，收益直观 |
| 4 | 方案三 用例生成质量提升 | 需对接生成链路，工作量中等 |
| 5 | 方案四 全局任务中心 | 涉及后端任务存储与 WebSocket，工作量最大，可最后做 |
