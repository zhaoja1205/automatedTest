# SWE.1～SWE.6 关联、阶段独立执行与软件测试平台化方案

## 文档信息

| 项目 | 内容 |
|---|---|
| 文档名称 | SWE.1～SWE.6 关联、阶段独立执行与软件测试平台化方案 |
| 适用工程 | `test_runner_web` |
| 创建日期 | 2026-12-17 |
| 状态 | 待开发（交给 VS Code 编码代理实施） |
| 关联文档 | `backend/docs/platform_profile_plan.md`（SWE.6 平台化配置已实现部分） |

---

## 0. 背景与目标

工具目前已经具备 ASPICE SWE.1～SWE.6 的能力，但分散在互不相连的模块里：

- SWE.1/2/3 在「ASPICE 文档」模块，数据在 `project.json` 的 `aspice` 块；
- SWE.4 单元测试、SWE.5 集成测试是「本机目录」驱动，没有项目归属，也没有和 SWE.3 / SWE.2 的 ID 关联；
- SWE.6 软件测试有独立的 `project_type="test"` 项目壳、用例版本、四层 profile 平台化配置，但与 ASPICE 项目是两条独立记录，用例与需求没有关联字段。

本次方案要解决四件事：

1. **SWE.1～6 关联**：同一项目、同一 ID 链、同一张追溯矩阵。
2. **阶段独立使用**：项目只做部分阶段（例如只做 SWE.3 + SWE.4，或只做 SWE.6）时不受影响，可单独进入、单独执行、单独导出。
3. **SWE.6 绑定项目但独立执行**：项目归属与阶段关联解耦；测试用例可以关联到任意 SWE 阶段，也可以不关联。
4. **UI 重布局与 SWE.6 平台化**：以项目为中心的阶段式布局；平台模板让每个项目都能直接复用 SWE.6 能力。

### 核心设计原则

| 原则 | 含义 |
|---|---|
| **执行独立** | 任何阶段的执行/生成不依赖上游数据；上游缺失时降级而不是阻断 |
| **关联可选** | 阶段之间、用例与 SWE 节点之间的关系放在独立的 link 表里，多对多，可为空 |
| **追溯按项目裁剪** | 项目用 `scope` 声明启用哪些阶段，用 `trace_policy` 声明关联是宽松（loose）还是严格（strict） |
| **统一项目实体** | 一个 `project_id` 一张 `project.json`，各阶段数据块可空 |
| **执行与追溯解耦** | 跑测试只依赖「项目 + 用例 + 平台 profile」；追溯是事后聚合视图 |
| **ID 稳定 + 降级别名** | 上游缺失时降级编号；上游补齐后只新增关联，不改已有编号，旧编号保留为别名 |

---

## 1. 现状盘点（代码核对基线）

| 阶段 | 现有模块 / 关键文件 | 数据位置 | 现有 ID / 关联 |
|---|---|---|---|
| SWE.1 | `backend/app/api/aspice_routes.py`、`core/req_generator.py`、`core/aspice_validate.py`、`frontend/src/components/aspice/Swe1Step.tsx` | `project.json → aspice.swe1` | `OR→R`，有 V01–V19 校验。需求项字段 `test_case_id`（J 列）目前只是文本 |
| SWE.2 | `core/arch_generator.py`、`core/arch_sections.py`、`Swe2Step.tsx` | `aspice.swe2` | `R→A` 映射表、组件 `enabled` 开关 |
| SWE.3 | `core/arch_generator_swe3*.py`、`core/arch_skeleton_scanner.py`、`Swe3Step.tsx` | `aspice.swe3` | `A→D`，类/函数有 `design_id` |
| SWE.4 单元测试 | `api/unit_run_routes.py`、`api/unit_report_routes.py`、`frontend/src/pages/unittest/*` | 本机测试目录（无项目归属） | 用例注释 `CASE_BEGIN` 里手填「详细设计id」→ 报告列 `design_id`；`core/id_chain.py` 的 `derive_unit_test()` 已定义但未被调用 |
| SWE.5 集成测试 | `api/integration_routes.py`、`frontend/src/pages/integrationtest/*` | 本机测试目录（无项目归属） | 无报告、无 ID、无关联 |
| SWE.6 软件测试 | `api/routes.py`（`/api/projects`、`/api/profiles/*`）、`core/test_profile.py`、`core/profile_schema.py`、`core/hardware_match.py`、`core/dry_run.py`、`core/creator_store.py`、`frontend/src/pages/Dashboard.tsx`、`TestProjectsPage.tsx`、`PlatformConfigPage.tsx` | `project.json → test` + `test_cases/<version>/cases.json` | 用例字段 `requirement_id`（Excel「需求id」列，单值）；有四层 profile、内联 criteria、硬件匹配、Unresolved/HwMismatch、`test-platform` skill |

集成/关联现状：

- `creator_store._project_type()` 把项目分为 `aspice` / `test` / `creator`，`list_projects(project_type=...)` 各自过滤 —— **同一个项目要建两次**。
- `core/id_chain.py` 只实现了 `derive_or / derive_req / derive_arch / derive_detail / derive_unit_test`；SWE.5、SWE.6 规则只写在文件头注释里。
- `core/trace_uml.py` 的溯源模型只有 `OR → R → A → D`，端点：
  `GET /api/aspice/projects/{id}/trace/{ready,model,matrix,puml,sankey.svg}`。
- 前端 `frontend/src/components/Layout.tsx` 一级 Tab：`软件测试 / 单元测试 / ASPICE 文档 / 代码分析 / AI 配置`（按模块划分）。
- 路由注册（`backend/app/main.py`）：`/api`（routes）、`/api/casegen`（casegen + unit_run + unit_report + integration）、`/api/aspice`、`/api/classdiag`、`/api/seqdiag`、`/api/plantuml`、`/api/merge`。

---

## 2. 数据模型设计

### 2.1 统一项目实体

一个项目 = 一个 `project_id`，`project.json` 同时容纳六个阶段的数据块（均可空）：

```jsonc
{
  "project_id": "xxxxxxxxxxxx",
  "name": "某某相机项目",
  "project_code": "PREDEV",            // SWE.1 ID 派生根，可空（缺省取名称缩写或用户填）
  "platform": "hirain_bowneo",         // 平台模板引用，可空
  "trace_policy": "loose",             // loose | strict，默认 loose
  "scope": {                           // 阶段裁剪（见 2.2）
    "swe1": { "enabled": true },
    "swe2": { "enabled": true },
    "swe3": { "enabled": true },
    "swe4": { "enabled": false },
    "swe5": { "enabled": false },
    "swe6": { "enabled": true, "entry": "project" }
  },
  "aspice": { "swe1": {}, "swe2": {}, "swe3": {} },   // 现有结构不变
  "test": {
    "criteria": {}, "profile": "", "board": "",
    "active_case_version": "v3", "case_versions": ["v1", "v2", "v3"]
  },
  "unit": { "enabled": false, "test_root": "" },          // 新增 SWE.4 绑定
  "integration": { "enabled": false, "test_root": "" },   // 新增 SWE.5 绑定
  "id_aliases": [                                          // ID 降级别名，见 2.5
    // { "alias": "PREDEV-D001", "id": "PREDEV_001-R001-A001-D001" }
  ],
  "created_at": "...", "updated_at": "..."
}
```

要点：

- `project_type` 字段保留用于读取旧数据，**新逻辑不再用它筛选入口**。`creator_store.list_projects()` 改为默认不过滤，或新增 `list_all_projects()`。
- `aspice` 块缺失时按现有 `_default_aspice()` 仍可补默认；`test` / `unit` / `integration` 块缺失时按需补默认（`_migrate_project_inplace` 已做读时迁移，照此扩展）。
- 关联关系不放 `project.json`，单独存 `links.json`（见 2.3），避免 `save_project()` 整文件覆盖时丢失或互相踩写。

### 2.2 阶段裁剪 `scope`

```jsonc
"scope": {
  "swe1": { "enabled": true },                         // 是否在项目里启用该阶段
  "swe2": { "enabled": false },
  "swe3": { "enabled": true, "entry": "standalone" },  // 独立进入，不等 SWE.2
  "swe4": { "enabled": true },
  "swe5": { "enabled": false },
  "swe6": { "enabled": true, "entry": "project" }      // 绑定项目即可执行
}
```

语义：

- `enabled=false`：UI 的 stepper 不展示（或显示为「未启用，可开启」），**不参与门禁 / 覆盖率分母 / 文档导出**；已有数据不被删除。
- `enabled=true`：该阶段可以独立进入、独立执行、独立导出。
- 默认策略：新项目默认 6 个阶段全部 enabled（用户可在项目设置里关掉不做的）；迁移旧项目时按已有数据自动推断（见 §8）。

### 2.3 关联模型 `links`（独立文件）

存储位置：`runtime/creator_projects/<project_id>/links.json`

```jsonc
{
  "links": [
    {
      "id": "l_xxxxxxxx",
      "from_type": "swe6_case",     // 发起方节点类型
      "from_id": "FUNC_0012",       // 用例 case_key / case_id（SWE.6 需带 case_version，见下）
      "case_version": "v3",         // from 为 swe4/swe5/swe6 用例时必填；其余为空
      "to_type": "swe3_detail",     // 被关联的 SWE 节点类型
      "to_id": "PREDEV_001-R001-A001-D001",
      "relation": "tests",          // tests（测试覆盖）| relates（相关）
      "source": "manual",           // manual | auto | import
      "created_at": "2026-12-17 10:00:00"
    }
  ]
}
```

节点类型 `from_type` / `to_type` 枚举：

| 值 | 含义 | ID 示例 |
|---|---|---|
| `swe1_req` | SWE.1 软件需求 | `PREDEV_001-R001` |
| `swe2_arch` | SWE.2 组件/架构项 | `PREDEV_001-R001-A001` |
| `swe3_detail` | SWE.3 详细设计（类/函数） | `PREDEV_001-R001-A001-D001` |
| `swe4_case` | SWE.4 单元测试用例 | `<design_id>-F01.01` 或降级 ID |
| `swe5_case` | SWE.5 集成测试用例 | `<arch_id>-I001` 或降级 ID |
| `swe6_case` | SWE.6 软件测试用例 | `case_key` / `case_id` |

约束：

- 一条用例可以关联多个节点，一个节点可以有多条用例关联（多对多）。
- 用例不关联任何节点是合法状态（`loose` 模式下只提示，不报错）。
- 新建/更新/删除 link 的 API 见 §5。
- `TestCase.requirement_id`（Excel「需求id」列，SWE.6 现有单值字段）在用例载入项目时自动生成 `source="import"` 的 link（to_type 尝试解析为 `swe1_req` 或匹配已存在的 SWE 节点）；原字段保留兼容。
- 关联的存储与解析新建 `backend/app/core/link_store.py`。

### 2.4 SWE.4 / SWE.5 项目绑定

只存绑定目录，不复制测试文件：

```jsonc
"unit": { "enabled": true, "test_root": "/abs/path/to/unit_tests" },
"integration": { "enabled": true, "test_root": "/abs/path/to/integration_tests" }
```

- 绑定后，单元测试执行/报告页只展示该项目绑定的 `test_root` 下的用例；也可以继续用独立目录模式（未绑定项目时行为与现在一致）。
- SWE.4 用例标识在报告解析时确定：`design_id`（来自 CASE_BEGIN 注释）+ `case_no`；若 `design_id` 匹配 SWE.3 的 `design_id`，自动建 link（`source="auto"`），不匹配则标「待关联」。

### 2.5 ID 规则：补齐 5/6 级 + 降级别名

保持 SWE.1～3 现有规则不变：

```
OR       {项目代号}_{序号:03d}                      PREDEV_001
SWE.1    {OR}-R{序号:03d}                           PREDEV_001-R001
SWE.2    {SWE.1}-A{序号:03d}                        PREDEV_001-R001-A001
SWE.3    {SWE.2}-D{序号:03d}                        PREDEV_001-R001-A001-D001
```

新增/补全（`backend/app/core/id_chain.py`）：

```
SWE.4    {SWE.3}-F{函数序号:02d}.{用例序号:02d}       ...-D001-F01.01     derive_unit_test() 已有
SWE.5    {SWE.2}-I{序号:03d}                        ...-A001-I001        derive_integration_id() 新增
SWE.6    {SWE.1}-T{序号:03d}                        ...-R001-T001        derive_sw_test_id() 新增
```

**上游缺失时的降级编号**（同一项目内序号递增）：

```
SWE.4  {项目代号}-F{函数序号:02d}.{用例序号:02d}        PREDEV-F01.01
SWE.5  {项目代号}-I{序号:03d}                         PREDEV-I001
SWE.6  {项目代号}-T{序号:03d}                         PREDEV-T001
```

**别名**：上游补齐后，把旧降级 ID 登记进项目 `id_aliases`（`{alias, id}`），**不重编已有编号**。新增解析函数：

```python
def resolve_id(project: dict, raw_id: str) -> str: ...  # alias → 正式 ID，找不到原样返回
```

供 `trace_uml`、校验、关联解析统一调用。

> 注意：SWE.6 现有 `case_id` 来自 Excel 或生成器（如 `FUNC_001`），不要强行改写。`derive_sw_test_id` 用于「由需求派生用例」的场景；`links` 是权威关联，不以 ID 字符串推断。

---

## 3. 阶段独立执行设计

### 3.1 每个阶段的独立入口

| 阶段 | 独立入口（不依赖上游） | 产出 |
|---|---|---|
| SWE.1 | 上传需求源 / 手工录入 / AI 候选 | 需求台账、docx + xlsx |
| SWE.2 | 手工建组件 / 导入已有映射表 | 架构文档、映射表 |
| SWE.3 | 直接上传源码扫描模块/函数（现有 push D 扫描） | 详细设计文档、`design_id` 列表 |
| SWE.4 | 绑定单元测试目录 → 执行 / 报告（现有能力 + 项目绑定） | 单元测试报告 |
| SWE.5 | 绑定集成测试目录 → 执行（现有能力 + 项目绑定） | 执行结果（报告后续补） |
| SWE.6 | 绑定项目 → 生成/上传用例 → 执行 → 报告（现有能力） | 执行记录、报告、覆盖率 |

### 3.2 阶段状态计算

新增 `backend/app/core/stage_status.py`：

```python
def compute_stage_status(project: dict, links: list[dict] | None = None) -> dict:
    """返回每个 enabled 阶段的状态：
    {
      "stages": {
        "swe1": {"enabled": true, "status": "empty|partial|ready|blocked",
                 "stats": {...}, "warnings": [...], "gate_messages": [...]},
        ...
      },
      "overall": {"enabled": [...], "completed": [...], "missing": [...]}
    }
    """
```

- `status` 判定只看本阶段自身数据是否齐全；上游缺失记入 `warnings`（loose）或 `gate_messages`（strict）。
- `enabled=false` 的阶段状态固定 `disabled`，不参与 overall。
- 新增路由模块 `backend/app/api/project_stage_routes.py`（注册在 `/api`，路径 `/projects/{project_id}/stages`）。

### 3.3 门禁策略

| 模式 | 行为 |
|---|---|
| `loose`（默认） | 任何阶段可独立导出/执行；缺失上游显示 warning；追溯页把缺失节点放「未关联」分组 |
| `strict` | 仅对 `scope.enabled=true` 的阶段要求双向追溯完整（例如导出 SWE.6 报告前要求每条启用的需求至少有一条 SWE.6 用例关联）；**执行本身仍不阻断**，只在导出/评审门禁处校验 |

现有 `trace_uml.check_ready()` 的 `ready/missing/messages` 逻辑改为基于 `scope` 计算：只把 enabled 阶段的缺失列为 `missing`。

### 3.4 SWE.6 绑定项目但独立执行

- 现有项目壳（`/api/projects` + session `project_id` + `case_versions`）就是"绑定项目"；执行链路 `routes.py /execute/start`、`executor_adapter.py` 只依赖 session 的用例、SSH/工作区配置、`test_profile.load_profile(profile_schema.project_criteria_ref(project))`，**本来就不依赖 `aspice` 数据**。
- 本次只需：
  1. 确认 SWE.6 执行前不调用任何 `aspice` 相关门禁；
  2. 项目工作台进入 SWE.6 时，未启用 SWE.1～3 也不弹"请先完成 SWE.x"；
  3. 执行完成后，用 `link_store` 把结果按关联节点汇总到追溯覆盖率（见 §4）。

---

## 4. 追溯模型扩展（`core/trace_uml.py`）

在现有 `OR → R → A → D` 基础上增加三个测试层节点和边：

```
OR → R(SWE.1) → A(SWE.2) → D(SWE.3) → F(SWE.4 单元用例)   [F 挂 D]
                              ↘ I(SWE.5 集成用例)          [I 挂 A]
     R ───────────────────────→ T(SWE.6 软件测试用例)       [T 挂 R，可同时挂 A]
```

改动点：

1. `build_trace_model(project, links=None)` 新增返回：
   - `unit_cases`: `[{id, name, design_id, linked_to, last_status}]`
   - `integration_cases`: `[{id, name, arch_id, linked_to, last_status}]`
   - `sw_cases`: `[{id, name, req_ids, arch_ids, case_version, last_status}]`
   - `unlinked`: `{requirements: [...], details: [...], cases: [...]}` —— 未关联的节点
   - `coverage` 增加：
     - `requirements_with_sw_test`
     - `requirements_sw_test_pass_rate`
     - `details_with_unit_test`
     - `arch_with_integration_test`
     - `sw_cases_total / linked / unlinked`
2. `build_coverage_matrix(model)` 列为：组件（现有）| SWE.3 详设 | SWE.4 | SWE.5 | SWE.6；行仍为需求。
3. `to_sankey_static()` 支持 6 列（OR | R | A | D | 测试用例）；`to_mindmap(level=...)` 增加 `unit/integration/sw`。
4. 新端点（可沿用 `aspice_routes.py` 现有 `/projects/{id}/trace/*`，或抽到 `project_trace_routes.py`）：
   - `GET /api/projects/{id}/trace/summary`：六阶段节点数、覆盖率、未关联清单。
   - 现有 `/trace/model` `/trace/matrix` `/trace/puml` `/trace/sankey.svg` 扩展输出（向后兼容：旧字段保留，新字段追加）。
5. `check_ready()` 依据 `scope`：只要求 enabled 阶段有数据；`trace_policy=loose` 时缺失上游只给 `warnings`。
6. 执行结果回读：读 `history_store` 中 `project_id` 归属且 `case_version` 匹配的最新执行记录，填入 `last_status`/通过率；无执行记录时为 `NT`。

---

## 5. 后端 API 清单

### 5.1 新增 / 扩展接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/projects/summary` | 项目列表（全部类型统一），每项含阶段状态摘要、覆盖率、最近执行时间。保留现有 `GET /api/projects`（test 过滤）兼容旧前端 |
| `POST` | `/api/projects` | 扩展创建：接受 `name, project_code, platform, scope`（现有仅 name/profile/board） |
| `GET/PUT` | `/api/projects/{id}/scope` | 读取 / 更新阶段裁剪 |
| `GET/POST/DELETE` | `/api/projects/{id}/links` | 关联查询（支持 `?from_type=&from_id=&to_type=&to_id=&case_version=`）/ 新增（支持批量 `links: []`）/ 删除 `DELETE /links/{link_id}` |
| `POST` | `/api/projects/{id}/links/auto` | 自动关联：按 `design_id` / `requirement_id` / 降级 ID 匹配生成 `source="auto"` 的 link，返回匹配与未匹配统计 |
| `GET` | `/api/projects/{id}/stages` | 六阶段状态（`stage_status.compute_stage_status`） |
| `PUT` | `/api/projects/{id}/unit/bind` | 绑定/解绑单元测试目录 `{test_root}` |
| `PUT` | `/api/projects/{id}/integration/bind` | 绑定/解绑集成测试目录 `{test_root}` |
| `GET` | `/api/projects/{id}/trace/summary` | 六阶段追溯汇总 + 未覆盖清单 |
| `GET` | `/api/projects/{id}/trace/coverage` | 需求覆盖率 / 用例关联统计 |
| `GET` | `/api/platforms` | 平台模板列表（见 §7） |
| `GET/POST/DELETE` | `/api/platforms/{name}` | 读取 / 创建保存 / 删除平台模板 |
| `POST` | `/api/projects/from-platform` | 选平台模板一键建项目（复制板卡/判据/用例模板引用 + 生成 scope 默认） |

### 5.2 现有接口的兼容要求

- `GET /api/projects`（无 project_type 过滤的变体）继续返回旧前端期望的结构，新页面用 `/summary`。
- `GET/POST /api/aspice/projects/*` 全部保留；项目实体统一后它们直接操作同一个 `project.json`。
- `PUT /api/projects/{id}/profile`、`/criteria`、`/api/profiles/*` 全部保留。
- 单元/集成测试的现有 `/api/casegen/unit-test/*`、`/api/casegen/integration-test/*` 新增可选 `project_id` 参数；不传时按旧行为。

---

## 6. UI 重布局方案

### 6.1 一级导航收敛（`frontend/src/components/Layout.tsx`）

现在一级 Tab 是「软件测试 / 单元测试 / ASPICE 文档 / 代码分析 / AI 配置」。改为 4 个：

```
项目 | 执行工作台 | 代码分析 | 配置
```

- 原「ASPICE 文档」「单元测试」「集成测试」「软件测试」入口全部进入「项目」下的项目工作台；
- 「配置」收纳 AI 配置、SSH、工作区、文件清理、文件推送、平台配置、说明书；
- 旧路由保留并重定向到新路径（见 6.6）。

### 6.2 项目列表页（`frontend/src/pages/projects/ProjectListPage.tsx`）

替代 `AspiceProjectsPage.tsx` + `TestProjectsPage.tsx` 的列表角色。每行显示：

- 项目名称、项目代号、绑定平台 / 板卡
- **SWE.1～6 六格阶段进度条**（颜色：未启用灰 / 未开始 / 进行中 / 完成 / 有警告；hover 显示缺失项）
- 需求数、需求测试覆盖率、SWE.6 通过率、最近执行时间
- 操作：「继续」（进项目工作台，定位到上次停留的阶段）、「导出」（列出各阶段可导出物）

新建项目弹窗/向导：填名称、项目代号 → 选平台模板（可不选）→ 确认 scope（默认六阶段全开，可勾选只做哪几个阶段）→ 创建并进入 SWE.1（或选中的第一个阶段）。

### 6.3 项目工作台（`frontend/src/pages/projects/ProjectWorkspacePage.tsx`）

路由 `/projects/:projectId/:stage?`（`stage ∈ swe1..swe6 | trace`）。页面结构：

```
┌──────────────────────────────────────────────────────────────────────────┐
│ PREDEV 相机项目   平台: hirain_bowneo ▾   用例版本: v3 ▾   [项目设置] [导出] │
├──────────────────────────────────────────────────────────────────────────┤
│ ①SWE.1 需求 → ②SWE.2 架构 → ③SWE.3 详设 → ④SWE.4 单元 → ⑤SWE.5 集成 → ⑥SWE.6 软件测试 → 追溯 │
│  12 条已采纳     8 个组件      23 个函数      45 用例/92%    12 套件      通过率 87%        │
├──────────────────────────────────────────────────────────────────────────┤
│  当前阶段内容区（复用现有组件：Swe1Step/Swe2Step/Swe3Step、单测页、集成页、执行页、追溯页）│
└──────────────────────────────────────────────────────────────────────────┘
```

- 顶部 stepper 常驻，点击切换阶段；未启用阶段显示灰格，可点击后在「项目设置」里开启；
- 每个阶段页顶部有统一工具条：本阶段状态 Tag（`stage_status`）、「校验」「导出」「下一步」；
- 阶段间不强制跳转：任何阶段可直接进入；上游缺失时提示条为**黄色可关闭提示**（loose），不弹窗阻断；
- 页头平台/用例版本选择器复用 `TestProjectsPage` 已实现的下拉逻辑（`buildProfileOptions` / `buildBoardOptions` 在 `TestProjectsPage.tsx` 内有导出，可迁到公用组件）；
- 右侧（或底部）折叠的「阶段概览卡」：覆盖率、未覆盖需求数、HwMismatch、Unresolved、最近执行。

### 6.4 SWE.6 执行页（重构 `Dashboard.tsx` 布局）

改成三栏，执行时不再跳页：

```
┌ 左侧：项目/版本/页签 ┬ 中间：统计卡 + 用例表格 ┬ 右侧：执行控制 ─┐
│ 项目：PREDEV ▾       │ [全部][Pass][Fail][NT]…│ [开始执行] [停止] │
│ 版本：v3 ▾           │ 筛选：状态/类型/关联/硬件│ 进度 12/45       │
│ 页签：全部/功能/故障… │ 用例表格（勾选、排序）   │ 当前用例 + 日志预览│
│                      │ 新增列：关联(SWE 节点)、 │ 人工确认按钮区    │
│                      │ 需求 ID、硬件匹配         │                  │
└──────────────────────┴──────────────────────────┴──────────────────┘
```

- 用例表格新增「关联」列：显示已关联的 SWE 节点 Tag，点击打开关联编辑器（搜索 `swe1_req/swe2_arch/swe3_detail` 节点，多选；也可留空）；
- 「执行日志」「板端实时日志」做成可折叠抽屉（现有 `LogViewer` / `BoardLogPage` 组件嵌入），执行期间不离开；
- `CaseGenPage`（软件测试用例生成）收进 SWE.6 阶段内的子 Tab「用例生成」，生成完成可直接「存为项目用例版本」；
- 执行记录 / 测试报告按当前项目过滤（沿用 `history_store` 的 `project_id` 字段）。

### 6.5 追溯页（`frontend/src/pages/projects/ProjectTracePage.tsx`）

- 矩阵视图：行=需求（R），列分组：SWE.2 组件 | SWE.3 详设 | SWE.4 单元 | SWE.5 集成 | SWE.6 软测；符号 ● 已覆盖 / ○ 仅到上层 / - 未关联；
- 未覆盖/未关联清单：按阶段分组，行内「去补用例」「去关联」按钮直达对应阶段；
- 6 列桑基图（复用 `to_sankey_static` 扩展）；
- 现有 `TraceDiagramDrawer.tsx` 的图（mindmap / puml）保留，并入本页。

### 6.6 路由与重定向（`frontend/src/App.tsx`）

| 旧路由 | 新去向 |
|---|---|
| `/aspice/projects`、`/projects` | `/projects`（项目列表） |
| `/aspice/edit/:projectId` | `/projects/:projectId/swe1`（保留 `?stage=`） |
| `/aspice/new` | `/projects/new` |
| `/unittest/run`、`/unittest/report`、`/unittest/config` | `/projects/:projectId/swe4`（单测配置仍在配置页） |
| `/integrationtest/run`、`/casegen/integration` | `/projects/:projectId/swe5` |
| `/`（Dashboard 测试执行） | `/projects/:projectId/swe6`；无项目上下文时落在项目列表 |
| `/casegen`、`/casegen/merge` | `/projects/:projectId/swe6?tab=casegen` / 保留 `/casegen/merge` |
| `/records/*`、`/logs/*` | 保留独立「执行工作台」下的入口，按项目过滤 |
| `/platform/profiles` | `/platforms`（平台模板页） |

### 6.7 可读性统一约定

- 状态颜色 / 中文名统一成一个常量模块（例如 `frontend/src/constants/stageStatus.ts`）：Pass/Fail/NT/NA/BLOCK/待确认/Unresolved/HwMismatch；
- 所有空状态给「下一步」按钮（如 SWE.1 无需求 → 「上传需求源」；SWE.6 无用例 → 「生成/上传用例」）；
- 不可用按钮要有 `Tooltip` 说明原因（不再静默置灰）；
- 页面右上角统一展示当前项目名称 + 阶段面包屑。

---

## 7. SWE.6 平台化（平台模板）

### 7.1 平台实体

新增 `backend/app/core/platform_store.py`，平台模板存 `backend/runtime/platforms/<name>/`：

```
runtime/platforms/hirain_bowneo/
  platform.yaml      # 元信息 + 引用（可内联）
  board.yaml         # 板卡事实：connection / middle / components / usable_mask_positions / mask_positions
  criteria.yaml      # criterion_mapping / oracles / semantic_hints
  case_templates/    # 用例模板库（JSON，见 7.2）
```

`platform.yaml` 示例：

```yaml
name: hirain_bowneo
description: 新石器 Hirain BowNeo 平台
board: boards/hirain_bowneo.yaml     # 也可内联
criteria: criteria.yaml
defaults:
  workspace: { ... }
  ssh_host: "nvidia@192.168.100.30"
case_templates:
  functional: default
  fault: default
```

- 与现有 `profiles/boards/*.yaml`、`profiles/projects/*.yaml` **不重复存放**：平台里能引用现有层就引用；`platform_store` 负责解析「平台 → board/criteria」并复制到项目 `test.criteria`（或写 `test.profile` 引用）。
- 复用现有校验：`profile_schema.validate_file` 的 schema 校验；物理事实字段（`usable_mask_positions`）缺失时 `pending_fields` 提示，不编造（与 `profile_skill.py` 一致）。

### 7.2 用例模板库

把 `frontend/src/utils/casegen/*Cases.ts` 里写死的生成参数/预设逐步移到平台模板：

```jsonc
// case_templates/functional.json
{
  "id": "default",
  "category": "functional",
  "name": "默认功能测试模板",
  "generator": "functional",
  "params": { /* 生成选项默认值：raw图 / YUV / ro / al / 内参 / th ... */ },
  "requirement_tags": [],     // 模板默认覆盖的需求分类（用于自动关联）
  "version": 1
}
```

- 项目生成用例时：平台模板默认值 + 项目覆写（存 `test.case_template_overrides`）；生成结果落 `test_cases/<version>/cases.json`；
- 生成器代码可以继续用现有前端逻辑，**第一步只做参数预设的平台化**，不做生成器重写。

### 7.3 新建项目一键复用

`POST /api/projects/from-platform { name, project_code, platform, scope }`：

1. 复制平台 `board` / `criteria` 引用到项目 `test`；
2. 默认 `scope` 六阶段全开；
3. 前端跳转到项目工作台 SWE.1（或用户选的阶段）。

平台模板管理与导入导出复用现有 `profile_skill.py`（skill 包导入 → 平台草稿）与 `test-platform` CLI（`backend/scripts/test_platform_cli.py`）。

---

## 8. 兼容与迁移

新增脚本 `backend/scripts/migrate_unify_projects.py`（可重复运行、幂等）：

- 遍历 `runtime/creator_projects/*/project.json`：
  - 已有 `aspice` 数据 → `scope.swe1..swe3 enabled=true`；
  - `project_type=="test"` 或有 `test` 块 → `scope.swe6 enabled=true`；若项目已有 `unit`/`integration` 绑定则开启对应阶段；
  - 无 `scope` 的旧数据默认：只启用有数据的阶段（避免老项目列表冒出大量空白阶段）；
  - `trace_policy` 缺省写 `loose`；
- 同名 aspice + test 项目**不自动合并**（写报告列出候选对），提供 `--merge-pairs` 人工确认参数；
- 不修改已有 SWE.1～3 ID；`id_aliases` 初始化为空；
- 迁移前备份 `project.json` 为 `project.json.bak-<日期>`。

---

## 9. 分阶段实施计划

| 阶段 | 任务 | 关键文件 | 验收 |
|---|---|---|---|
| **P1 数据地基** | 统一项目读取（`list_projects` 不再按类型过滤入口）；`scope` / `trace_policy` / `unit` / `integration` 默认块与读时迁移；`link_store.py`（links.json CRUD）；`id_chain` 补 `derive_integration_id` / `derive_sw_test_id` / `resolve_id` / alias；迁移脚本 | `core/creator_store.py`、`core/link_store.py`、`core/id_chain.py`、`scripts/migrate_unify_projects.py` | 新建项目一份 `project.json` 含 `scope`；`links` 读写正常；旧项目迁移后各模块列表无报错；pytest 新增用例全绿 |
| **P2 阶段独立与绑定** | `stage_status.py` + `/projects/{id}/stages`、`/scope`、`/unit/bind`、`/integration/bind`；SWE.4/5 页面支持项目绑定与独立目录两种模式；SWE.6 执行链路确认不依赖 aspice | `core/stage_status.py`、`api/project_stage_routes.py`、`api/unit_run_routes.py`、`api/integration_routes.py`、`api/creator_store` | 只启用 SWE.3+SWE.6 的项目可独立进入并执行；`/stages` 返回缺失只进 warnings；单测/集成绑定后只显示项目目录 |
| **P3 追溯扩展** | `trace_uml` 六层模型；覆盖率新增字段；矩阵/桑基扩展；`links/auto` 自动关联；`trace/summary` | `core/trace_uml.py`、`api/aspice_routes.py`（或新 `project_trace_routes.py`）、`core/link_store.py` | 有 SWE.6 用例关联后，`trace/matrix` 显示 SWE.6 覆盖；未关联归入 `unlinked`；`loose` 下缺上游不阻断 |
| **P4 UI 重布局** | 新一级导航（项目/执行工作台/代码分析/配置）；`ProjectListPage`；`ProjectWorkspacePage`（stepper + 阶段路由）；`ProjectTracePage`；SWE.6 执行三栏布局 + 关联列 + 关联编辑弹窗；旧路由重定向 | `frontend/src/components/Layout.tsx`、`pages/projects/*`、`pages/Dashboard.tsx`、`App.tsx`、`api/testProjectApi.ts`、`api/aspiceApi.ts` | 从项目列表进入工作台可依次走完六阶段；SWE.6 用例可编辑关联；页面构建通过 |
| **P5 平台模板** | `platform_store.py` + `/api/platforms/*`；平台页（`PlatformConfigPage` 升级为平台模板）；`/projects/from-platform`；用例模板库 JSON 与读取 | `core/platform_store.py`、`api/platform_routes.py`、`frontend/src/pages/PlatformConfigPage.tsx`、`pages/projects/ProjectCreatePage.tsx` | 选平台一键建项目带出 board/criteria；改平台默认后新项目生效，老项目不受影响 |

建议按 P1 → P2 → P3 → P4 → P5 顺序，P4 可与 P2/P3 并行（先搭布局骨架，数据接口按契约对接）。

---

## 10. 测试策略

后端 pytest（`backend/tests/`，沿用现有 `conftest.py` 与 fixtures）：

- `test_unified_project.py`：新旧项目创建/读取、`scope` 默认值、读时迁移幂等。
- `test_link_store.py`：links.json CRUD、多对多、按节点/用例过滤、用例版本隔离。
- `test_id_chain_levels.py`：SWE.5/6 派生、上游缺失降级编号、`resolve_id` 别名解析。
- `test_stage_status.py`：各阶段 status/warnings/disabled 计算；`strict` vs `loose`。
- `test_unit_project_binding.py` / `test_integration_project_binding.py`：绑定目录后扫描/报告仍走原逻辑；未绑定走旧逻辑。
- `test_trace_six_levels.py`：六层模型、覆盖率字段、未关联分组、`check_ready` 按 scope 计算。
- `test_platform_template.py`：平台模板读取/校验、`from-platform` 创建项目、`pending_fields` 不编造。
- `test_swe6_standalone.py`：仅有 SWE.6 阶段的项目执行/报告链路不依赖 `aspice` 数据。

前端：`npm run build` 通过；涉及现有页面改动的，保留旧路由重定向。

---

## 11. 风险与边界

| 风险 | 缓解 |
|---|---|
| `project.json` 并发写（`save_project` 整文件覆盖） | links 单独 `links.json` 写；`save_project` 保持单写入口并加锁/原子替换（临时文件 + rename） |
| 旧前端依赖 `GET /api/projects` 的 test 过滤语义 | 新页面用 `/api/projects/summary`，旧接口保持原样直到旧页面下线 |
| 旧项目 `project_type` 推断歧义 | 迁移脚本只按显式数据推断，候选合并只报告不自动做 |
| 用例 ID 既有命名（Excel 导入 `case_id` / 生成器 `FUNC_001`） | 不重写 ID；关联以 links 表为准，`derive_sw_test_id` 只用于需求派生场景 |
| 平台模板与现有 profile 重复/冲突 | 平台只引用已有 `boards/*.yaml` 与 criteria，不复制源；修改走 `profile_schema` 校验 |

**明确不做的事**：

- 不要求所有项目都启用六个阶段；
- 不重写现有 casegen 生成器算法（只做参数模板化）；
- 不重编 SWE.1～3 已有 ID；
- 不删除/改写现有接口与页面文件（旧路由保留重定向）；
- 不自动跨项目合并同名 aspice/test 项目（只出候选报告）。

---

## 12. 附录：关键文件索引

| 用途 | 文件 |
|---|---|
| 项目存储 / 迁移 | `backend/app/core/creator_store.py` |
| ID 规则 | `backend/app/core/id_chain.py` |
| 追溯模型 | `backend/app/core/trace_uml.py` |
| ASPICE 路由 | `backend/app/api/aspice_routes.py` |
| 测试项目与 profile 路由 | `backend/app/api/routes.py` |
| 单元测试 | `backend/app/api/unit_run_routes.py`、`unit_report_routes.py` |
| 集成测试 | `backend/app/api/integration_routes.py` |
| Profile 分层 / 校验 | `backend/app/core/test_profile.py`、`profile_schema.py`、`profile_skill.py` |
| 平台化计划（已实现） | `backend/docs/platform_profile_plan.md` |
| 用例模型 | `backend/app/core/test_case.py` |
| 前端布局 / 路由 | `frontend/src/components/Layout.tsx`、`frontend/src/App.tsx` |
| SWE.6 执行页 | `frontend/src/pages/Dashboard.tsx` |
| 测试项目页 | `frontend/src/pages/TestProjectsPage.tsx` |
| 平台配置页 | `frontend/src/pages/PlatformConfigPage.tsx` |
| ASPICE 向导 | `frontend/src/pages/aspice/AspiceWizardPage.tsx`、`components/aspice/Swe{1,2,3}Step.tsx` |
