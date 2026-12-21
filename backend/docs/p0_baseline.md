# P0 基线记录（2026-12-17）

> 分支：`phase5-dev`（从 `master` 切出）
> 环境：后端 `backend/venv/bin/python`（pytest 9.2.0 / fastapi 0.111.0）

## 1. 后端测试基线

命令：`cd backend && ./venv/bin/python -m pytest -q`

| 项 | 结果 |
|---|---|
| 收集用例 | 964 → 新增 P0 测试后 1001 |
| P0 新增测试 | 37 passed（`test_project_schema.py` / `test_json_store.py` / `test_migrate_dry_run.py` / `test_project_type_guard_lock.py`） |
| 全量结果 | **1000 passed, 1 failed** |
| 既有失败（P0 之前已存在，未改动相关文件） | `tests/test_class_uml_emit.py::test_placeholder_when_parent_missing` — `TypeError: emit_class_diagram() got an unexpected keyword argument 'parents'` |

## 2. 前端构建基线

命令：`cd frontend && npm run build`（`tsc && vite build`）

**失败（P0 之前已存在，P0 未改动任何前端文件）**：

- `src/components/aspice/Swe1Step.tsx(86,23)` TS2345：`source_type: string` 不能赋给 `Swe1SourceType | undefined`
- `src/components/aspice/swe1/IngestWizard.tsx(15,54)` TS6133：`Collapse` 声明未使用

## 3. 运行时项目数据基线

`backend/runtime/creator_projects`：19 个含 `project.json` 的项目

| project_type | 数量 |
|---|---|
| aspice | 12 |
| test | 2 |
| 无类型 | 4 |
| creator | 1 |

- 带 `scope` 的项目：0
- 迁移 dry-run（只读）：`python scripts/migrate_unify_projects.py`
  - 12 个 aspice → `swe1,swe2,swe3`；2 个 test → `swe6`；其余无类型/creator → 无启用阶段
  - 同名候选合并对：0
  - 运行前后 `runtime/creator_projects` 无变更

## 4. 接口契约快照

- 文件：`tests/fixtures/contract_baseline.json`（79 项）
- 覆盖接口：`GET /api/aspice/projects`、`GET /api/projects`、每个项目的 `/info`、`/trace/ready`、`/trace/model`、`/trace/matrix`
- 校验：`python scripts/snapshot_api_contract.py --check tests/fixtures/contract_baseline.json` → “契约快照兼容：无删除/类型变化”（连续两次结果一致）

## 5. P0 交付物状态

| 编号 | 交付物 | 状态 |
|---|---|---|
| D1 | `docs/swe1_6_contracts.md` | 完成 |
| D2 | `app/core/project_schema.py` | 完成 |
| D3 | `app/core/json_store.py` | 完成 |
| D4 | `scripts/migrate_unify_projects.py`（只读 dry-run，`--apply` 拒绝） | 完成 |
| D5 | `scripts/snapshot_api_contract.py` + `tests/fixtures/contract_baseline.json` | 完成 |
| D6 | 4 个 P0 测试文件 | 完成，37 passed |
| D7 | 本文件 | 完成 |

## 6. 进入 P1 前遗留确认

- 既有单测失败与前端 TS 错误均早于 P0 存在，不在 P0 范围内修复；P1 回归对比时以本基线为准。
- `project_type="unified"` 取值已按 P0 设计落地到契约文档，待 P1 实现时确认。
