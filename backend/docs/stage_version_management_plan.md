# 阶段版本管理方案（每项目每阶段多版本 · 人工标记版本号 · 冲突覆盖确认）

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | 阶段版本管理方案（Stage Version Management） |
| 适用工程 | `test_runner_web` |
| 创建日期 | 2026-12-18 |
| 状态 | 待评审 → 交开发实施 |
| 相关代码 | `backend/app/core/creator_store.py`、`backend/app/api/routes.py`、`backend/app/api/aspice_routes.py`、`backend/app/api/project_stage_routes.py`、`backend/app/main.py`、`frontend/src/pages/projects/ProjectWorkspacePage.tsx`、`frontend/src/components/aspice/Swe2Step.tsx`、`Swe3Step.tsx`、`frontend/src/api/testProjectApi.ts`、`frontend/src/api/aspiceApi.ts` |

---

## 1. 背景与目标

目前只有 **SWE.6 测试用例** 有版本管理（`test_cases/<version>/cases.json` + `test.case_versions` / `active_case_version`），SWE.1～SWE.5 都只有一份“当前值”，`doc_meta.version`、`history`、`reviews` 只是文档封面的版本号与修订表格，不保存历史内容快照。

目标：

1. 每个项目、每个阶段（swe1～swe6）都可以保存多份内容版本；
2. 保存版本是**人工主动触发**：在阶段页输入版本号 + 备注，点「保存版本」；
3. 版本号与现有版本冲突时，**后端返回冲突，前端弹窗提醒是否覆盖**，用户确认后才覆盖（不静默覆盖）；
4. 与现有数据结构和保存接口兼容，旧项目零迁移成本。

---

## 2. 现状梳理（改造依据）

### 2.1 各阶段数据的存放位置

全部在 `runtime/creator_projects/<project_id>/project.json`（`creator_store._project_file`）：

| 阶段 | 数据字段 | 说明 |
|---|---|---|
| swe1 | `aspice.swe1`（requirements / topology / kpi / risks / current_step） | 单份当前值 |
| swe2 | `aspice.swe2`（mappings / components / overview / software_design / resources / alternative_arch / integration / doc_meta） | 单份当前值 |
| swe3 | `aspice.swe3`（overview / terms / composition / modules / performance / function_evaluation / common_defs / integration / doc_meta / history / reviews / push_d） | 单份当前值 |
| swe4 | `unit`（`enabled` / `test_root`，统一项目字段） | 只有绑定配置，内容在外部目录 |
| swe5 | `integration`（`enabled` / `test_root`，统一项目字段） | 同上 |
| swe6 | `test_cases/<version>/cases.json` + `test.case_versions` / `active_case_version` | **已有**多版本 |
| trace | 派生（`link_store` + 各阶段当前值） | 无独立内容 |

`STAGES = ("swe1", "swe2", "swe3", "swe4", "swe5", "swe6")` 定义在 `backend/app/core/project_schema.py`。

### 2.2 现有保存接口

| 接口 | 位置 | 落盘 |
|---|---|---|
| `PUT /api/aspice/projects/{id}` | `aspice_routes.py` `save_aspice_project` | 整包更新 `aspice.swe1/swe2/swe3`（浅合并） |
| `PUT /api/aspice/projects/{id}/swe1`、`/swe2`、`/swe3` | `aspice_routes.py` | 单阶段覆盖写 |
| `ModuleDesignEditor` debounce 自动保存 | `ModuleDesignEditor.tsx:350+` | 调 `saveSwe3(projectId, { modules })` |
| `POST /api/cases/save-to-project` | `routes.py:798` | `save_test_cases`，**同名版本静默覆盖** |
| `POST /api/cases/load-from-project` | `routes.py:737` | 加载并 `set_active_case_version` |
| `GET/DELETE /api/projects/{id}/case-versions[/{version}]` | `routes.py:686 / 722` | 列出 / 删除（active 不可删） |
| `creator_store.save_test_cases` / `next_case_version` / `set_active_case_version` / `delete_case_version` | `creator_store.py:211-335` | SWE.6 用例版本目录读写 |

现有 `save_test_cases` 遇到同名版本直接覆盖，没有冲突提示；其余阶段的保存接口没有版本概念。

---

## 3. 核心模型：工作副本 + 不可变版本快照

### 3.1 两层结构

- **工作副本（working copy）**：就是现在 `project.json` 里的当前值（`aspice.swe1/swe2/swe3`、`unit`、`integration`、`test`）。所有现有保存接口、自动保存、导出、追溯、执行继续读写它，**接口行为不变**。
- **版本快照（snapshot）**：人工点「保存版本」时，把该阶段工作副本**全量拷贝**为一份不可变快照，按阶段落盘；修改内容只改工作副本，只有再次“保存版本并确认覆盖”才会改快照。

### 3.2 落盘布局

```
runtime/creator_projects/<project_id>/
├── project.json                         # 工作副本 + stage_versions 索引（轻量）
├── test_cases/<version>/cases.json      # SWE.6 现有版本目录，沿用
├── test_cases/<version>/<original>.xlsx # SWE.6 上传原件，沿用
└── versions/
    ├── swe1/<canonical>.json
    ├── swe2/<canonical>.json
    ├── swe2/.history/<canonical>.rev1.json   # 覆盖前的旧内容备份
    ├── swe3/...
    ├── swe4/...
    ├── swe5/...
    └── swe6/<canonical>.json            # 可选：统一索引里的 swe6 元信息（内容仍读 test_cases）
```

- 快照文件为 UTF-8 JSON：`{ "schema": 1, "stage": "swe2", "version": "V1.0", "meta": {...}, "content": {...} }`。
- 目录项名使用版本的 **canonical 名**（见 §4.2），文件里保存用户输入的原始 `name` 用于展示。
- 快照单文件体量：swe1/swe2/swe3 为几十 KB～几百 KB，全量拷贝足够简单可靠；不做增量 diff。

### 3.3 `project.json` 新增顶层字段 `stage_versions`

```json
{
  "stage_versions": {
    "swe2": {
      "active": "V1.0",
      "versions": {
        "v1.0": {
          "name": "V1.0",
          "note": "评审版",
          "created_at": "2026-12-18 10:00:00",
          "created_by": "",
          "updated_at": "2026-12-18 10:05:00",
          "based_on": "v0.9",
          "revision": 1,
          "sha256": "……",
          "size": 12345,
          "status": "released",
          "content_file": "versions/swe2/v1.0.json"
        }
      }
    },
    "swe6": {
      "active": "v2",
      "versions": {
        "v1": { "name": "v1", "note": "", "source": "test_cases", "created_at": "…", "updated_at": "…", "revision": 1, "sha256": "…" },
        "v2": { "…": "…" }
      }
    }
  }
}
```

- `versions` 的 key 为 canonical 名（小写化结果），`name` 为展示名。
- `active` 指向当前生效版本的 canonical 名；缺失 / 空表示尚未使用版本管理。
- `stage_versions` 缺失时一切按现状工作（懒加载，兼容旧项目）。

### 3.4 各阶段快照内容边界

| 阶段 | 快照 `content` | 说明 |
|---|---|---|
| swe1 | `aspice.swe1` 整段 | 需求、映射前置数据 |
| swe2 | `aspice.swe2` 整段 | 含 overview / software_design / resources / doc_meta |
| swe3 | `aspice.swe3` 整段，**去掉 `push_d.engineering`** | 设计内容 + `doc_meta/history/reviews` 全量；`push_d` 中的 `has_camera_security`、`module_code_sources`、`focus_functions`、`scan_indices` 随版本走；共享的 `engineering_src/` 源码树不进快照，只在 `meta.refs.engineering = { zip_name, uploaded_at, total_files }` 记录溯源 |
| swe4 | `project.unit`（`enabled`/`test_root`） | 外部目录内容不拷贝，仅绑定配置快照 |
| swe5 | `project.integration`（`enabled`/`test_root`） | 同上 |
| swe6 | 现有 `test_cases/<version>/cases.json`（及同名 xlsx） | 内容不重复存；`stage_versions.swe6` 只放元信息，`active` 与 `test.active_case_version` 双向同步 |
| trace | — | 派生结果，不建版本（由各阶段 active 版本 + links 实时计算） |

> 注意：工程源码树 `engineering_src/` 是 SWE.2 / SWE.3 共享的大资产（见 `swe2_swe3_engineering_upload_plan.md`），**不做按阶段快照**；SWE.4/5 的内容在用户绑定的外部目录，快照只记录绑定路径与摘要，不能冻结外部文件。

---

## 4. 人工保存版本号与冲突覆盖

### 4.1 交互流程

1. 阶段页头（SWE.1～SWE.6 统一操作条）显示：
   - `生效版本` 下拉（列出该阶段已有版本，带时间/备注/大小）
   - `版本号` 输入框 + `备注` 输入框（版本号可预填：已有 active 版本号、该阶段 `doc_meta.version` 或 `v{N}`）
   - 「保存版本」按钮
2. 用户输入版本号（如 `V1.0`）点「保存版本」：
   - 前端先调用该阶段现有保存接口把工作副本落盘（等同现在的“保存”，防止保存的快照漏掉未落盘编辑）；
   - 再 `POST /api/projects/{project_id}/stages/{stage}/versions`，body `{ "name": "V1.0", "note": "评审版" }`。
3. 后端在项目级版本锁内检查该阶段下是否已有同名版本（按 canonical 名判重，大小写不敏感）：
   - **不存在** → 写快照、写索引、`active` 设为该版本，返回 201：`{ "saved": true, "overwritten": false, "version": {...} }`。前端提示“已保存版本 V1.0”。
   - **已存在** → 返回 **409**，不写任何数据：

     ```json
     {
       "detail": {
         "code": "version_exists",
         "message": "版本号 V1.0 已存在",
         "stage": "swe2",
         "version": {
           "name": "V1.0",
           "created_at": "2026-12-17 09:00:00",
           "updated_at": "2026-12-17 09:00:00",
           "created_by": "",
           "note": "初版",
           "size": 12345,
           "sha256": "……",
           "revision": 1,
           "active": false,
           "status": "released",
           "referenced_runs": 0
         }
       }
     }
     ```

4. 前端收到 409 弹 `Modal.confirm`：
   - 标题：`版本号 V1.0 已存在，是否覆盖？`
   - 内容：展示已有版本的创建时间 / 更新时间 / 备注 / 大小 / 是否生效版本；`referenced_runs > 0` 时用醒目文案提示“该版本已被 N 条执行记录引用，覆盖后这些记录对应的内容会变化”。
   - 按钮：**覆盖**（`okText` 红色 danger）/ **取消**（用户可改版本号后重试）。
5. 用户点「覆盖」→ 再次提交 `{ "name": "V1.0", "note": "...", "force": true }` → 后端覆盖并返回 `{ "saved": true, "overwritten": true, "version": {...} }`；前端提示“已覆盖版本 V1.0（原内容已备份）”。

### 4.2 版本号规范化与校验（后端为准，前端同步提示）

- 先 `strip()` 去首尾空白；空 → 400 `版本号不能为空`。
- 长度 1～64 字符。
- 禁止字符：路径分隔符 `/` `\`，以及 `: * ? " < > |`；版本号不能是 `.` 或 `..`（防止目录穿越）。正则建议：`^[^\\/:*?"<>|\x00-\x1f]+$`。
- **canonical 名** = `name.strip().lower()`（判重与文件目录名用它），展示用原始输入 `name`。这样 `V1.0` 与 `v1.0` 视为同一版本，冲突提示中展示已存在版本的原始名字。
- 前端输入框实时提示非法字符；最终校验以后端返回 400 为准。

### 4.3 覆盖语义与留痕

- 覆盖 = 用当前工作副本替换该版本快照的 `content`，并更新 `updated_at`、`revision += 1`、`sha256`、`size`；`created_at`、`created_by` 保留；`note` 用本次提交的备注（留空则保留旧备注，或不更新，由实现统一：**非空才更新**）。
- 覆盖前把旧内容备份到 `versions/<stage>/.history/<canonical>.rev<N>.json`（N 为旧 revision）；`revision` 用于区分备份。备份保留最近若干份（如 10 份）即可。
- 追加操作审计（追加写 `versions/.audit.jsonl` 或 `stage_versions.<stage>.audit` 轻量列表）：`{ time, action: "overwrite", version, old_sha256, new_sha256 }`。
- `status`：默认 `released`；提供 `draft`/`archived` 可选（P1）。无论状态，覆盖都必须带 `force: true`（即必须经过前端确认）。
- `referenced_runs` 计算：SWE.6 用 `history_store.list_runs` 统计 `case_version == 该版本` 的运行记录数；其它阶段暂为 0（未来执行记录带上阶段版本引用后再补）。
- 并发：查重 + 备份 + 写快照 + 改索引必须在**同一把锁**内完成，锁文件 `versions/.lock`（或复用 `json_store.file_lock` 对项目锁文件），避免两个标签页同时保存同名版本时绕过确认互相覆盖。`force: true` 时也在锁内重新确认版本是否存在。

### 4.4 保存后对工作副本的影响

- 保存版本**不改变工作副本内容**（它本来就是从工作副本拍出来的）；只更新索引 `active`。
- 若该阶段存在 `doc_meta.version`（SWE.2 / SWE.3），可选将本次版本号同步写入 `doc_meta.version`（默认开启，和导出封面一致）；保存后 `history` 表可追加一行 `{date, version: name, author: created_by, change: note}`（如果用户未手工维护）。

---

## 5. 其它版本操作

### 5.1 切换生效版本（激活）

`POST /api/projects/{project_id}/stages/{stage}/versions/{name}/activate`

1. 查该阶段快照存在（不存在 404）；
2. 把该快照 `content` 写回工作副本（swe1/swe2/swe3 → `aspice.<stage>`；swe4/swe5 → `project.unit` / `project.integration`；swe6 → `set_active_case_version` 并更新 `test.active_case_version`）；
3. `stage_versions.<stage>.active = canonical(name)`；
4. 返回最新版本列表。

前端提示：“已切换到版本 V1.0，当前未保存的编辑会被覆盖（如需保留请先保存为新版本）”。切换前建议先把当前工作副本按现有接口落盘（防止丢刚编辑的内容）——若用户想保留改动，应先「保存版本」再切。

### 5.2 删除版本

`DELETE /api/projects/{project_id}/stages/{stage}/versions/{name}`

- `active` 版本不可删（400，与现有 SWE.6 `delete_case_version` 一致），需先切到别的版本；
- 被引用（`referenced_runs > 0`）的版本默认拒绝删除（409），或允许 `?force=true` 删除（P1 决定）；
- 删除会移除快照文件及 `.history` 下对应备份；SWE.6 删除仍调用现有 `delete_case_version` 并同步索引。

### 5.3 查看版本内容 / 对比（P1）

- `GET .../versions/{name}` → 返回快照 `content`（用于预览，不写工作副本）。
- `GET .../versions/{name}/diff?against=<other|working>` → 摘要级差异（各阶段字段统计 + 变化计数；swe6 按用例 case_key 对比）。P1 再做。

---

## 6. 接口设计汇总

统一挂在 `/api/projects/{project_id}/stages/{stage}/versions` 下（新文件 `backend/app/api/stage_version_routes.py`，`main.py` 注册；`stage` 校验必须在 `STAGES` 内）：

| 方法 | 路径 | 请求/响应 | 说明 |
|---|---|---|---|
| GET | `/stages/{stage}/versions` | → `{ stage, active, versions: [ { name, canonical, note, created_at, updated_at, created_by, revision, size, sha256, active, status, referenced_runs } ] }` | 版本列表（按 created_at 或名称排序） |
| POST | `/stages/{stage}/versions` | body `{ name, note?, force? }` → 201 `{ saved, overwritten, version }`；已存在且未 force → **409** `{ detail: { code: "version_exists", ... } }`；非法名 → 400 | 人工保存版本 / 确认覆盖 |
| GET | `/stages/{stage}/versions/{name}` | → `{ meta, content }` | 预览快照（不写工作副本） |
| POST | `/stages/{stage}/versions/{name}/activate` | → `{ active, versions }` | 切换生效版本（内容写回工作副本） |
| DELETE | `/stages/{stage}/versions/{name}` | → `{ message, versions }` | 删除非 active 版本 |
| POST | `/stages/{stage}/versions/{name}/clone` | body `{ new_name, note? }` → 201 / 409 | 基于旧版本新建（P1，可选） |
| GET | `/stages/{stage}/versions/{name}/diff?against=` | → 差异摘要 | P1 |

SWE.6 现有接口兼容：

- `GET /api/projects/{id}/case-versions`、`DELETE .../case-versions/{version}`、`POST /api/cases/save-to-project`、`POST /api/cases/load-from-project` 保持原行为不动；
- 新统一接口对 `stage=swe6` 内部委托现有 `creator_store.save_test_cases / set_active_case_version / delete_case_version`，并同步 `stage_versions.swe6` 索引；
- 现有 `save-to-project` 同名静默覆盖的问题：在本轮之外的调用方保持兼容（不强制改），新 UI 的「保存版本」走统一接口并带冲突确认。

---

## 7. 前端改造

### 7.1 公共组件 `StageVersionBar`

新增 `frontend/src/components/StageVersionBar.tsx`，放在 `ProjectWorkspacePage` 阶段页头（swe1～swe6 均有）：

```
生效版本 [V1.0 ▾]   版本号 [V1.0    ]   备注 [评审版        ]   [保存版本]
```

- 版本下拉：选中后若与当前 active 不同，弹确认「切换到该版本？当前工作副本将被版本内容替换」，确认后调 `activate` 并刷新页面数据（SWE.1～3 重新 `getAspiceProject` 回填 store；SWE.6 走 `loadCasesFromProject`；SWE.4/5 重新 `refresh`）。
- 「保存版本」：校验输入 → 调当前阶段的保存接口落盘工作副本 → 调 `POST .../versions`；捕获 409 → `Modal.confirm` 冲突弹窗（展示已有版本信息与 `referenced_runs` 提示）→ 用户确认后带 `force: true` 重提。
- 版本下拉项右侧操作：删除（Popconfirm；active/被引用时禁用并给 Tooltip 原因）。
- 保存/覆盖/切换成功用 `message.success/info` 提示；失败展示后端 detail。

### 7.2 API 客户端

新增 `frontend/src/api/stageVersionApi.ts`：

```ts
export const listStageVersions = (projectId: string, stage: StageKey) => api.get(...)
export const saveStageVersion = (projectId: string, stage: StageKey, body: { name: string; note?: string; force?: boolean }) => api.post(...)
export const activateStageVersion = (projectId: string, stage: StageKey, name: string) => api.post(...)
export const deleteStageVersion = (projectId: string, stage: StageKey, name: string) => api.delete(...)
```

注意 axios 对 409 的处理：在组件 `catch` 里读 `error?.response?.status === 409` 与 `error.response.data.detail`（`detail` 为对象时取 `detail.version` / `detail.message`）。

### 7.3 与现有 UI 的关系

- `ProjectWorkspacePage` 的 SWE.6 阶段已有“版本列表 + 保存当前用例到项目 + 上传 Excel”区块：第一阶段保留现有区块，另在页头加 `StageVersionBar`（stage=swe6），两者通过同一 active 同步（`handleSaveVersion` 成功后刷新 `listStageVersions`）；后续可合并为同一操作条。
- SWE.1/SWE.2/SWE.3 的“保存”按钮保留（保存工作副本）；新增的「保存版本」额外创建/覆盖快照。
- SWE.2/SWE.3 导出前仍会自动 `saveAspiceProject` 落盘工作副本，不影响版本快照。

---

## 8. 兼容、迁移与注意事项

- 旧项目无需迁移：`stage_versions` 缺失时列表为空、`active` 为空；第一次保存版本自动创建字段与目录。
- 现有读写接口（`PUT /aspice/projects/{id}`、`/swe1|swe2|swe3`、`save-to-project` 等）继续只写工作副本；不改其响应结构（避免破坏契约快照 `tests/fixtures/contract_baseline.json`）。
- 追溯/状态/导出仍读工作副本（即当前生效版本的内容），行为不变。
- 快照里 `swe3.push_d.engineering` 剔除、只在 meta.refs 记录摘要；切换旧版本不会清掉当前 `engineering_src/`。
- 版本号只允许安全字符 + canonical 小写，防止目录穿越与大小写重名。
- 锁：`stage_version_store` 内部用 `versions/.lock` 串行化；`creator_store.get_project/save_project` 自身的 `file_lock` 保留，注意不要在持锁期间再调用会重复加锁的函数导致嵌套问题（实现时把“读写 project.json”放在版本锁内，内部直接调 `creator_store.get_project` / `save_project`，必要时提供不加锁的内部辅助）。
- SWE.4/5 快照仅绑定配置；切换版本只改绑定路径，不改外部目录内容。
- 快照大小与数量：单阶段快照几十 KB 级，无需分页；版本列表按 `created_at` 倒序展示。

---

## 9. 改造任务清单

### P0：核心版本保存 + 冲突覆盖确认

| # | 任务 | 涉及文件 | 验收 |
|---|---|---|---|
| 0-1 | 新增 `backend/app/core/stage_version_store.py`：版本名规范化/校验、`stage_versions` 索引读写、快照读写、`save_version`（含冲突检测 + 备份 + 审计）、`list_versions`、`activate_version`、`delete_version`、`get_versions`；阶段内容提取/写回函数（swe1/2/3 从 `aspice.<stage>`，swe4/5 从 `unit`/`integration`，swe6 委托 `creator_store` 用例版本） | 新文件；`creator_store.py` 如需内部辅助 | 单元测试见 2-1 |
| 0-2 | 新增 `backend/app/api/stage_version_routes.py`：上述 5 个接口（GET list / POST save / GET one / POST activate / DELETE）；409 冲突返回 `detail.code="version_exists"` 含版本摘要；注册到 `main.py` | 新文件、`backend/app/main.py` | curl 手工：首次保存 201；同名再保存 409；带 `force:true` 200 且 `overwritten:true`；非法名 400 |
| 0-3 | SWE.6 接入统一接口（stage=swe6 走 `creator_store` 用例版本目录，并同步 `stage_versions.swe6`）；`referenced_runs` 用 `history_store.list_runs` 统计 | `stage_version_store.py`、`history_store.py` | 保存 swe6 版本后 `GET /stages/swe6/versions` 可见；被执行记录引用的版本 `referenced_runs>0` |
| 0-4 | 前端 `StageVersionBar` 组件：版本下拉 + 版本号/备注输入 + 保存版本；409 弹 `Modal.confirm` 展示冲突版本信息与引用数，确认后 `force` 覆盖；接入 `ProjectWorkspacePage` 的 swe1～swe6 阶段页头 | 新 `frontend/src/components/StageVersionBar.tsx`、`frontend/src/api/stageVersionApi.ts`、`ProjectWorkspacePage.tsx` | 页面手工验收见 §10 |

### P1：切换/删除/预览/差异与体验

| # | 任务 | 说明 |
|---|---|---|
| 1-1 | 切换生效版本：确认弹窗 → `activate` → 刷新该阶段数据（swe1～3 重新拉 aspice 回填 store；swe6 走 `loadCasesFromProject`；swe4/5 `refresh`）；active 版本在页头展示 | 防止切换覆盖未保存编辑的提示 |
| 1-2 | 删除版本：非 active 才可删；`referenced_runs > 0` 给出警告或拒绝（按产品选择）；成功后刷新列表 | 与 SWE.6 `delete_case_version` 语义对齐 |
| 1-3 | `GET .../versions/{name}` 预览 + `diff` 摘要接口和前端对比入口 | 可选 |
| 1-4 | 保存版本时同步 `doc_meta.version`（SWE.2/SWE.3）与 `history` 追加行；`created_by` 可配置（暂空或会话标识） | 与导出封面一致 |
| 1-5 | 版本 `clone`（基于旧版本新建）与 `status`（draft/released/archived） | 可选 |

### P2：测试与收尾

| # | 任务 | 验收 |
|---|---|---|
| 2-1 | 新增 `backend/tests/test_stage_versions.py`：覆盖 ① 首次保存 swe2 版本 201、生成快照文件与索引；② 同名（含大小写不同 `V1.0` vs `v1.0`）保存返回 409 且不改动快照；③ `force:true` 覆盖成功、`revision` 递增、`.history` 有旧备份、`overwritten:true`；④ 非法版本号 400；⑤ `activate` 后工作副本内容变为快照内容、`active` 更新；⑥ active 版本删除 400；⑦ 非 active 删除成功；⑧ swe4/swe5 绑定字段快照与切换；⑨ swe6 接入后 `case_versions` 兼容；⑩ 旧项目无 `stage_versions` 时列表为空且保存自动初始化 | `cd backend && ./venv/bin/python -m pytest -q tests/test_stage_versions.py` 全过 |
| 2-2 | 回归：`./venv/bin/python -m pytest -q`（基线 1021 passed + 1 个既有失败 `test_class_uml_emit.py::test_placeholder_when_parent_missing`）；契约快照 `./venv/bin/python scripts/snapshot_api_contract.py --check tests/fixtures/contract_baseline.json`（只允许新增接口/字段，不删改既有响应） | 无新增失败 |
| 2-3 | 前端 `cd frontend && npm run build` | 通过 |

---

## 10. 验收清单（用户视角）

1. 打开任意项目 → 任意阶段（如 SWE.2）→ 页头出现「生效版本 / 版本号 / 备注 / 保存版本」。
2. 输入 `V1.0` 点「保存版本」→ 提示“已保存版本 V1.0”；版本下拉出现 `V1.0` 且为生效版本；再次保存同名版本，弹出「版本号 V1.0 已存在，是否覆盖？」。
3. 冲突弹窗里能看到已有版本的创建时间/备注/大小/引用数；点「取消」不产生任何改动；点「覆盖」→ 快照更新，提示已覆盖，`revision` 递增，旧内容留有备份。
4. 输入 `v1.0`（与 `V1.0` 大小写不同）同样触发冲突提示；输入含 `/`、`:` 等非法字符被拒绝并有明确提示。
5. `V2.0` 保存成功后，从下拉切回 `V1.0`（确认）→ 该阶段页面内容与 V1.0 快照一致；切回 `V2.0` 内容恢复。
6. 删除非生效版本成功；删除生效版本被拒绝并提示先切换；被引用版本有警告。
7. SWE.1～SWE.6 每个阶段都能独立保存/覆盖/切换版本，互不影响；SWE.6 现有版本列表/加载/保存行为不变。
8. 刷新浏览器后版本列表与 active 仍正确（索引在 `project.json`，快照在 `versions/`）。
9. 新后端测试通过；既有 pytest 基线、契约快照、前端 build 无新增失败。
