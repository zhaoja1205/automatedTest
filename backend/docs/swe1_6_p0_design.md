# SWE.1～SWE.6 关联方案 · P0 阶段设计（契约与基线冻结）

> 上游方案：`docs/swe1_6_link_and_platform_plan.md`（§9 只列了 P1～P5）
> 本文档定义 P1 之前的 **P0：只做契约、基线和存储原语，不改任何现有行为**。
> 状态：待评审，评审通过后才进入编码。

---

## 1. 对方案的理解（先讲清楚为什么）

现状不是"缺功能"，而是**同一个项目被拆成了几套互不相认的记录**：

- ASPICE 项目（`project_type=aspice`，数据在 `aspice` 块）和测试项目（`project_type=test`，数据在 `test` 块 + `test_cases/`）是两条记录，同一个项目要建两次；
- SWE.4 / SWE.5 没有项目归属，只有本机目录；
- SWE.6 用例只有单值 `requirement_id`，和 SWE.1/2/3 的 ID 链没有结构化关联。

方案要解决的不是"把流程串起来"，而是反过来：

| 原则 | 实际含义 |
|---|---|
| 执行独立 | SWE.6 跑测试只看「项目 + 用例版本 + 平台 profile」，不查 `aspice`；SWE.3 可以直接扫描源码，不等 SWE.2 |
| 关联可选 | 阶段之间、用例与 SWE 节点之间用独立 `links.json` 存多对多，**允许为空**；没有关联也能跑、也能导出（loose 模式） |
| 追溯是事后视图 | 追溯矩阵/覆盖率是从 `project.json` + `links.json` + 执行记录聚合出来的只读视图，不反过来阻塞执行 |
| 按项目裁剪 | `scope` 声明这个项目做哪几个阶段，未启用的阶段不进门禁、不进覆盖率分母、不进导出 |
| ID 稳定 | 上游缺失时用降级编号（如 `PREDEV-T001`），上游补齐后只登记别名 `id_aliases`，**不重编已有 ID** |

所以 P1～P5 的顺序是对的（数据地基 → 阶段独立 → 追溯 → UI → 平台模板），但直接进 P1 有三个现实风险，必须先用 P0 压住：

1. **现有代码把 `project_type == "test"` 当能力判定**：`creator_store.py` 有 4 处、`routes.py` 有 4 处 `_project_type(project) != "test"` 守卫（`save_test_cases`、`set_active_case_version`、`set_project_profile`、profile/criteria 路由等）。统一项目一旦同时有 `aspice` 和 `test` 块，`_project_type()` 的推断会失真，这些守卫会直接拒绝写入。这是 P1 第一个会踩的坑，P0 必须先把规则定死。
2. **`save_project()` 是整文件覆盖写，没有锁、没有原子替换**；P1 要加 `links.json` 和读时迁移，如果并发写/半截写没有约定，迁移脚本跑一次就可能丢数据。
3. **没有契约快照**：23 个现有 `runtime/creator_projects` 项目、0 个带 `scope`；`GET /api/aspice/projects/{id}`、`/trace/*` 等旧接口被旧前端依赖。P1 改 `list_projects` 和默认结构后，怎么证明"旧行为没变"需要事先有基线。

---

## 2. P0 的目标与边界

**目标一句话**：把方案里所有"数据长什么样、谁读谁写、旧行为怎么算没变"的问题在纸面和最小原语层面定死，让 P1 只做业务实现。

**P0 做**：

- 数据契约（schema + 默认值 + 枚举 + 校验规则）
- 项目类型/能力判定规则（解决 `_project_type` 守卫冲突）
- 存储原语：原子写 + 每项目文件锁 + 迁移幂等约定
- 只读的迁移 dry-run 脚本 + 候选合并报告（不写盘）
- 基线：现有接口响应快照、pytest 基线、前端构建基线
- 契约测试（纯 schema/原语/兼容性，不涉及新业务逻辑）

**P0 不做**：

- 不加任何新路由（`/stages`、`/links`、`/platforms` 全部留到 P1/P2/P5）
- 不改 `list_projects` 的过滤语义、不改 `create_project` 产出、不改 `_migrate_project_inplace` 行为
- 不写 `links.json`、不写 `scope` 到旧项目
- 不动前端任何文件
- 不新增依赖（锁用标准库即可）

---

## 3. P0 工作项

### P0-1 数据契约文档 + schema 模块

新增 `backend/app/core/project_schema.py`，**只放常量、默认值构造函数和纯校验函数**，不读写磁盘：

```python
STAGES = ("swe1", "swe2", "swe3", "swe4", "swe5", "swe6")
TRACE_POLICIES = ("loose", "strict")
LINK_NODE_TYPES = ("swe1_req", "swe2_arch", "swe3_detail",
                   "swe4_case", "swe5_case", "swe6_case")
LINK_RELATIONS = ("tests", "relates")
LINK_SOURCES = ("manual", "auto", "import")

def default_scope() -> dict: ...          # 六阶段全 enabled，trace_policy 缺省 loose
def default_unit() -> dict: ...           # {"enabled": False, "test_root": ""}
def default_integration() -> dict: ...    # 同上
def normalize_scope(raw: dict | None, *, legacy_infer: bool = False) -> dict: ...
def validate_scope(scope: dict) -> list[str]: ...   # 返回错误信息列表，不抛异常
def validate_link(link: dict) -> list[str]: ...
```

契约要点（与方案 §2 对齐，这里补上实现层歧义）：

| 字段 | 规则 |
|---|---|
| `scope.<stage>` | 必须 dict；`enabled` 缺省 `false`（对旧项目）/ `true`（仅新项目由 `default_scope()` 给）；`entry` 只允许 `"project" \| "standalone"`，缺省 `"project"` |
| `trace_policy` | `"loose" \| "strict"`，缺省 `"loose"`；非法值读时回退 `loose` 并记 warning，不报错 |
| `unit` / `integration` | `{"enabled": bool, "test_root": str}`；`test_root` 为空时 `enabled` 必须为 `false`（校验规则，由绑定时保证） |
| `id_aliases` | `[{"alias": str, "id": str}]`；`alias` 全局唯一；只在 `resolve_id` 里查，不参与 ID 派生 |
| `links.json` | `{"links": [Link]}`；`Link` 字段 `id / from_type / from_id / case_version / to_type / to_id / relation / source / created_at`；`from_type` 为 `swe4_case/swe5_case/swe6_case` 时 `case_version` 必填且非空；`from_id != to_id` |
| link id | `l_` + 8 位 hex（`uuid4().hex[:8]`） |
| `stage_status` 输出 | `{"stages": {stage: {enabled, status, stats, warnings, gate_messages}}, "overall": {enabled, completed, missing}}`；`status ∈ disabled/empty/partial/ready/blocked`（P2 实现，P0 只冻结结构） |

契约测试 `tests/test_project_schema.py`：默认值、非法值回退、link 必填校验、scope 往返幂等。

### P0-2 项目类型 / 能力判定规则（关键决策）

**现状问题**：`_project_type()` 把 `project_type` 缺省时按内容推断，`test` 优先于 `aspice`。统一项目同时有 `aspice` 和 `test` 块，推断会变成 `test`，而旧守卫写的是 `_project_type(project) != "test"` → 拒绝，但反过来旧 `aspice` 项目加了 `test` 块后也会被误判。

**P0 决定（写进契约，P1 落地）**：

1. `project_type` 字段**保留、只读兼容**，新逻辑不再用它做过滤或能力判定。
2. 新增纯函数 `project_capabilities(project) -> set[str]`（放 `creator_store.py` 或 `project_schema.py`），按数据块是否存在返回能力集：`aspice` / `test` / `unit` / `integration`。
3. 旧守卫 `_project_type(project) != "test"` 在 P1 统一替换为 `"test" not in project_capabilities(project)`；P0 只写规则和一条针对现有 `_project_type()` 的**行为锁定测试**（确保 P0 期间不改它）。
4. 推断规则固定为：显式 `project_type` 优先 → 有 `test` 块 → `creator` 数据 → `aspice` 内容 → `creator`。统一项目创建时**显式写** `project_type="unified"`，避免推断；旧代码读 `"unified"` 时 `_project_type()` 落到推断分支，按上面的顺序会命中 `test`（若有 `test` 块）或 `aspice`（有内容），因此旧接口不炸。
5. `list_projects(project_type=...)` 的过滤语义 P0 期间保持原样；P1 新增 `list_all_projects()` 与 `/api/projects/summary`，旧接口不动。

> 这一点需要在评审时确认：如果希望统一项目 `project_type` 仍写 `"aspice"` 或 `"test"`，则第 4 条要改，但第 2、3 条（能力判定取代类型判定）不变。

### P0-3 存储原语

新增 `backend/app/core/json_store.py`（约 80 行，标准库）：

```python
def atomic_write_json(path: str, data, *, indent: int = 2) -> None:
    # 写同目录临时文件 + fsync + os.replace；失败清理临时文件
def read_json(path: str, default=None): ...
@contextmanager
def file_lock(path: str, timeout: float = 5.0): ...
    # 基于 fcntl.flock 的排他锁，锁文件 <path>.lock；超时抛 TimeoutError
```

约定：

- `creator_store._save()` / `save_project()` 改走 `atomic_write_json`，并在 `save_project` 外层加项目级 `file_lock`（P1 接入，P0 只交付原语与单测）；
- `links.json` 的读改写也走同一把项目锁（锁文件放项目目录下 `.lock`，两类文件共用，避免两把锁互相看不到）；
- 读时迁移（`_migrate_project_inplace`）**永不落盘**，只有显式 `save_project` 才写；
- 迁移脚本写盘前备份 `project.json.bak-YYYYMMDD-HHMMSS`。

契约测试 `tests/test_json_store.py`：并发 20 线程写不出现半截 JSON、异常时不留临时文件、锁超时行为。

### P0-4 迁移 dry-run（只读）

新增 `backend/scripts/migrate_unify_projects.py`，**P0 版本只实现 `--dry-run`（默认）**：

- 扫描 `runtime/creator_projects/*/project.json`，按方案 §8 规则在内存里算出 `scope` / `trace_policy` / `unit` / `integration` 建议值；
- 输出报告：每个项目 `project_type`、推断依据、建议 scope、是否与同名另一类型项目构成候选对；
- 不写任何文件；`--apply` 参数在 P0 里只打印"P1 启用"并退出非零，避免误用。

基线数据（当前本地）：23 个项目，`test` 2 / `aspice` 12 / 无类型 4 / `creator` 1，带 `scope` 的 0 个。迁移后预期：12 个 aspice 开 swe1~swe3，2 个 test 开 swe6，其余按数据块推断，且不得产生空白阶段。

### P0-5 兼容基线快照

新增 `backend/scripts/snapshot_api_contract.py` + `backend/tests/fixtures/contract_baseline/`：

- 用 FastAPI `TestClient` 对当前 23 个项目的只读接口（`/api/aspice/projects`、`/api/aspice/projects/{id}`、`/trace/ready|model|matrix`、`/api/projects?project_type=test`、`/api/projects/{id}/criteria` 等）录一份 JSON 快照；
- P1 完成后重跑对比，**只允许新增字段，不允许删除/改类型**；
- 同时记录 pytest 收集数量与前端 `npm run build` 结果，作为回归基线。

（注：当前 `backend` 环境未装 pytest，执行 P0 时需先确认测试环境/虚拟环境路径，基线里写明所用解释器。）

### P0-6 测试与验收脚手架

- 新增测试文件（P0 只含 schema / 原语 / 行为锁定）：
  `test_project_schema.py`、`test_json_store.py`、`test_project_type_guard_lock.py`、`test_migrate_dry_run.py`
- 沿用 `conftest.py` 的 `_isolate_store_base_dirs`，不新增全局 fixture；迁移 dry-run 测试用 `tmp_path` 造 3 类最小项目。
- 新增 `backend/docs/swe1_6_contracts.md`（从 P0-1 契约表生成/维护），作为 P1～P5 的共同参照。

---

## 4. 交付物清单

| 编号 | 交付物 | 路径 | 说明 |
|---|---|---|---|
| D1 | 数据契约文档 | `backend/docs/swe1_6_contracts.md` | scope/links/stage_status/ID 规则/能力判定 |
| D2 | schema 模块 | `backend/app/core/project_schema.py` | 纯常量+默认值+校验，不碰磁盘 |
| D3 | 存储原语 | `backend/app/core/json_store.py` | 原子写 + 文件锁 |
| D4 | 迁移 dry-run | `backend/scripts/migrate_unify_projects.py` | P0 只读 |
| D5 | 契约快照 | `backend/scripts/snapshot_api_contract.py` + fixtures | 兼容性对比基线 |
| D6 | P0 测试 | `backend/tests/test_project_schema.py` 等 4 个文件 | 全绿 |
| D7 | 基线记录 | `backend/docs/p0_baseline.md` | pytest 数量、build 结果、项目统计 |

---

## 5. 验收标准（Exit Criteria）

1. `project_schema.py` 覆盖方案 §2.1～2.5 的全部字段与枚举；契约文档中每条规则都有对应测试或明确标注"P2 实现"。
2. `json_store` 并发/异常单测通过；现有 `creator_store` 测试不受影响（P0 不改其调用）。
3. `migrate_unify_projects.py --dry-run` 对当前 23 个项目输出完整报告且**零写盘**（对比运行前后 `runtime/creator_projects` 的 mtime/哈希）。
4. 兼容快照脚本可重复运行，两次结果一致。
5. 现有后端 pytest 全量通过、前端 `npm run build` 通过（作为 P0 退出基线写入 `p0_baseline.md`）。
6. 评审确认 §P0-2 第 4 条的 `project_type="unified"` 取值方案。

---

## 6. 与 P1 的衔接

P0 结束后，P1 只需做：

- `creator_store`：`list_all_projects()`、读时补 `scope/trace_policy/unit/integration/id_aliases`（调用 `project_schema`）、`save_project` 接入 `json_store` 原语、`create_project` 支持 `scope` 等参数；
- `link_store.py`：`links.json` CRUD（用 `project_schema.validate_link` + `json_store` 锁）；
- `id_chain.py`：`derive_integration_id` / `derive_sw_test_id` / 降级编号 / `resolve_id`；
- 迁移脚本 `--apply`。

P0 不产出任何用户可见变化，P1 开始才是方案 §9 的数据地基。

---

## 7. 风险与待确认

| # | 事项 | P0 处理 |
|---|---|---|
| 1 | `project_type="unified"` 是否可接受（影响旧 `_project_type()` 推断） | 评审确认；备选：不写 unified，按内容推断，但必须同时完成能力判定替换 |
| 2 | pytest 当前环境未安装 | 执行 P0 时先确认 venv（`test_runner_app/.venv` 无 pytest，需找 `backend/.venv` 或 requirements） |
| 3 | 旧前端是否依赖 `GET /api/projects` 的 test 过滤 | P0 快照锁定现状，P1 保留旧接口 |
| 4 | 迁移 dry-run 对无类型项目的推断是否过宽 | P0 报告只列建议，`--apply` 留到 P1 人工确认 |
