# 统一项目数据契约（P0）

> 上游方案：`docs/swe1_6_link_and_platform_plan.md` §2
> 实现：`backend/app/core/project_schema.py`（常量/默认值/校验）、`backend/app/core/json_store.py`（原子写/锁）
> 本契约自 P1 起生效；P0 阶段只交付规则与纯函数，不改变现有读写行为。

## 1. 顶层字段（`project.json`）

| 字段 | 类型 | 默认 | 规则 |
|---|---|---|---|
| `project_id` | str | uuid 12 位 | 不变 |
| `project_type` | str | 新统一项目写 `"unified"` | 只读兼容；新逻辑用 `project_capabilities()` 判定能力，不再用它过滤入口 |
| `name` | str | — | 不变 |
| `project_code` | str | `""` | SWE.1 ID 派生根，可空 |
| `platform` | str | `""` | 平台模板引用（P5） |
| `trace_policy` | `loose \| strict` | `loose` | 非法值归一化为 `loose` |
| `scope` | dict | 六阶段全 enabled | 见 §2 |
| `aspice` | dict | 现有 `_default_aspice()` | 结构不变 |
| `test` | dict | 现有 `_default_test()` | 结构不变 |
| `unit` | dict | `{"enabled": false, "test_root": ""}` | 见 §3 |
| `integration` | dict | `{"enabled": false, "test_root": ""}` | 见 §3 |
| `id_aliases` | list | `[]` | 见 §5 |

读时迁移不落盘；只有显式 `save_project` 才写盘。

## 2. `scope`

```jsonc
{
  "swe1": { "enabled": true, "entry": "project" },
  "swe2": { "enabled": false, "entry": "project" },
  "swe3": { "enabled": true, "entry": "standalone" },
  "swe4": { "enabled": true, "entry": "project" },
  "swe5": { "enabled": false, "entry": "project" },
  "swe6": { "enabled": true, "entry": "project" }
}
```

- `STAGES = swe1..swe6`；`entry ∈ project | standalone`，缺省/非法回退 `project`。
- 归一化：`normalize_scope(raw, legacy_infer=...)`
  - 新项目（`legacy_infer=False`）：缺失阶段默认 `enabled=true`；
  - 旧项目迁移（`legacy_infer=True`）：缺失阶段默认 `enabled=false`。
- 语义：`enabled=false` 不参与门禁/覆盖率分母/导出，已有数据不删除。

## 3. `unit` / `integration` 绑定

- `{"enabled": bool, "test_root": str}`
- `enabled=true` 时 `test_root` 必须非空（`validate_binding` 拒绝空目录）。
- 只存目录绑定，不复制测试文件。

## 4. `links.json`（P1 实现存储，P0 冻结 schema）

位置：`runtime/creator_projects/<project_id>/links.json`

```jsonc
{ "links": [ { "id": "l_1a2b3c4d", "from_type": "swe6_case", "from_id": "FUNC_001",
               "case_version": "v3", "to_type": "swe1_req", "to_id": "PREDEV_001-R001",
               "relation": "tests", "source": "manual",
               "created_at": "2026-12-17 10:00:00" } ] }
```

- 节点类型：`swe1_req / swe2_arch / swe3_detail / swe4_case / swe5_case / swe6_case`。
- `relation ∈ tests | relates`；`source ∈ manual | auto | import`。
- `from_type ∈ {swe4_case, swe5_case, swe6_case}` 时 `case_version` 必填非空。
- `id` 格式 `l_` + 8 位十六进制；`from` 与 `to` 不能是同一节点。
- 多对多；空关联合法。

## 5. `id_aliases`

`[{"alias": "PREDEV-T001", "id": "PREDEV_001-R001-T001"}]`，`alias` 唯一；只用于 `resolve_id` 解析，不参与 ID 派生。

## 6. 项目能力判定

`project_capabilities(project) -> set[str]`：

| 能力 | 条件 |
|---|---|
| `aspice` | `aspice` 块为 dict，且 `project_type ∈ {aspice, unified}` 或有 aspice 内容（project_code / swe1 数据 / swe2 mappings） |
| `test` | `test` 块为 dict，或 `project_type == "test"`，或 `scope.swe6.enabled` 为真（旧 aspice 项目默认六阶段全开，工作台可进入 SWE.6，能力判定需与之一致） |
| `unit` | `unit` 块为 dict |
| `integration` | `integration` 块为 dict |

P1 起旧守卫 `_project_type(project) != "test"` 改为 `"test" not in project_capabilities(project)`；P0 期间旧规则保持不变（由 `test_project_type_guard_lock.py` 锁定）。

## 7. `stage_status` 输出结构（P2 实现）

```jsonc
{
  "stages": { "swe1": { "enabled": true, "status": "empty|partial|ready|blocked|disabled",
                        "stats": {}, "warnings": [], "gate_messages": [] } },
  "overall": { "enabled": ["swe1", "..."], "completed": [], "missing": [] }
}
```

## 8. 存储原语约定

- `atomic_write_json(path, data)`：同目录临时文件 → fsync → `os.replace`，失败清理临时文件。
- `file_lock(path, timeout=5.0)`：对 `<path>.lock` 加 `fcntl.flock` 排他锁，超时抛 `TimeoutError`。
- `project.json` 与 `links.json` 共用项目级锁（锁文件放项目目录下），读改写全程持锁。
- 迁移/读时迁移永不直接落盘；迁移脚本写盘前备份 `project.json.bak-<时间戳>`。

## 9. 兼容性

- `GET /api/projects`（test 过滤）、`GET /api/aspice/projects`、`/trace/*` 旧响应保持；P1 后只允许新增字段。
- 契约基线：`backend/tests/fixtures/contract_baseline.json`，用
  `python scripts/snapshot_api_contract.py --check tests/fixtures/contract_baseline.json` 校验。
