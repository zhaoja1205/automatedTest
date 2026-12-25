# CLAUDE.md

本文件为 Claude Code 在本仓库工作时提供上下文。项目文档、代码注释与提交信息以中文为主，回复请使用中文。

## 项目概览

**Test Runner Web（测试执行管理系统）** — Excel 测试用例驱动的 Web 测试执行平台，当前版本 **v4.0.0**（见 `VERSION`）。

- **后端**：Python 3.10+ / FastAPI / WebSocket / Paramiko / openpyxl / Anthropic SDK
- **前端**：React 18 / TypeScript / Vite / Ant Design / Zustand
- **入口**：后端 `backend/app/main.py`，前端 `frontend/src/App.tsx`
- **主要能力**：Excel 用例上传与解析 → SSH 下发执行 → AI 判定/失败分析/报告；用例生成；单元/集成测试；代码分析（类图/时序图/流程图）；ASPICE SWE.1/2/3 文档生成；平台配置 profile 管理

## 常用命令

```bash
# 一键启动（后端 :8000，前端 :3000）
./start.sh
./stop.sh

# 后端测试（优先跑与改动相关的单个文件）
cd backend && ./venv/bin/python -m pytest tests/ -q
cd backend && ./venv/bin/python -m pytest tests/test_xxx.py -q

# 前端类型检查 / 构建
cd frontend && npx tsc --noEmit
cd frontend && npm run build

# 平台 profile 命令行（详见 .claude/skills/test-platform/SKILL.md）
cd backend && ./venv/bin/python scripts/test_platform_cli.py <check|diff|probe|gen-criteria|diff-draft|export|import-skill> ...
```

- Python 解释器固定用 `backend/venv/bin/python`（venv 已被 gitignore）
- 后端 uvicorn 从 `backend/` 目录启动，运行时数据写在 `backend/runtime/`

## 目录速查

- `backend/app/api/` — 路由。主路由 `routes.py`；其他按业务分文件（`aspice_routes.py`、`casegen_routes.py`、`platform_routes.py`、`unit_run_routes.py`、`integration_routes.py`、`classdiag_routes.py`、`seqdiag_routes.py` 等）
- `backend/app/core/` — 业务核心（执行器 `executor_adapter.py`、命令解析 `command_parser.py`、SSH `ssh_manager.py`、会话 `session_store.py`、配置 `config_store.py`、profile 相关 `profile_*.py` / `platform_store.py`、ASPICE 相关 `arch_generator*.py` 等）
- `backend/app/ai/` — AI 能力层：`service.py`（`AIService` 统一入口）、`providers/`（anthropic/openai/ollama）、`prompts/`（提示词 + `registry.py`）。**业务代码不要直接拼 LLM 请求，优先走 `AIService`，提示词放 `prompts/` 并登记到 `registry.py`**
- `frontend/src/pages/`、`components/`、`stores/`、`api/`、`types/` — 页面、组件、Zustand store、API 封装、类型
- `backend/tests/` — pytest 测试（100+ 文件）；`conftest.py` 会把部分 store 的 `BASE_DIR` 重定向到临时目录
- `docs/` — 当前有效文档；`docs/archive/` 只作历史追溯，**不要引用归档文档作为当前实现依据**
- `backend/docs/` — 阶段性方案 / 设计文档

## 必须遵守的约定

1. **运行时数据不要提交**：`backend/runtime/`、`backend/uploads/`、`backend/logs/`、`backend/output/`、`backend/exports/` 均在 `.gitignore` 中；其中包含带密码的配置、上传文件和日志，不要写入文档、测试或提交信息。
2. **平台 profile 有正式/草稿之分**：`backend/runtime/profiles/` 下 `defaults.yaml`、`boards/<name>.yaml`、`projects/<name>.yaml` 为正式配置；`_drafts/` 为草稿。**不擅自改正式 profile，草稿需用户确认后才合入**；`<★需实测>` 占位符是物理事实，不得编造。涉及 profile 的检查/合并/探测/生成，先读 `.claude/skills/test-platform/SKILL.md`。
3. **不要顺手修既有失败**：看到与当前任务无关的既有失败测试（例如 `test_class_uml_emit`）不要修，除非用户点名。
4. **AI 判定语义**：v4.0.0 起规则引擎判定已弃用，AI 是唯一判定引擎；AI 未启用、调用失败或返回 `NEED_REVIEW` 时转人工确认（Review）。`ai_judge_mode` 字段仅保留兼容旧配置。AI 调用不做结果缓存。
5. **测试用例格式**：涉及测试步骤解析 / 预期结果编写时，先看 `docs/TEST_CASE_WRITING_RULES.md`。
6. **变更记录**：用户可见的改动同步更新 `CHANGELOG.md`（在顶部新增 `## [未发布] — YYYY-MM-DD — 标题` 条目，写清改动文件与原因）；版本发布同时更新 `VERSION`、`CHANGELOG.md` 和对应文档。
7. **Git 提交前缀**：`fix:` / `feat:` / `perf:` / `docs:` / `refactor:` / `style:` / `chore:`；详细规则见 `docs/GIT_WORKFLOW.md`。当前主线分支为 `master`。
8. **文档结构**：当前有效文档在 `docs/`：`ARCHITECTURE.md`、`DETAILED_DESIGN.md`、`DIAGRAMS.md`、`VERSION_ROADMAP.md`、`GIT_WORKFLOW.md`、`TEST_CASE_WRITING_RULES.md`、`测试执行管理系统_使用说明.docx`（由 `scripts/gen_user_manual.py` + `scripts/user_manual_content.py` 生成）。历史方案已移入 `docs/archive/`（见该目录 README）。文档中不要保留已被代码取代的模块名或流程。

## 常用排查入口

- 执行流程问题：`backend/app/core/executor_adapter.py`、`command_parser.py`、`ssh_manager.py`
- 会话 / 配置：`backend/app/core/session_store.py`、`config_store.py`、`backend/app/main.py` 的 session 中间件
- AI 能力：`backend/app/ai/service.py`、`backend/app/ai/providers/*`、`backend/app/ai/prompts/*`
- ASPICE 文档：`backend/app/api/aspice_routes.py`、`backend/app/core/arch_generator*.py`、`swe1_ingest.py`、`aspice_validate.py`
- 平台配置：`backend/app/core/profile_schema.py`、`profile_diff.py`、`profile_gen.py`、`platform_store.py`
- 前端路由与页面：`frontend/src/App.tsx` → `frontend/src/pages/`

> 若本文档与代码冲突，以代码为准，并在完成当前任务时一并修正文档。
