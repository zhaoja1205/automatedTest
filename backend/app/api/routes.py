"""
REST API 路由。

提供：用例管理、Excel 上传/下载、SSH 配置、工作区配置、执行控制、
执行历史记录、测试报告生成与管理。

所有路由通过 request.state.session (SessionState) 访问当前会话的隔离状态，
支持多个 PC 端同时独立测试。
"""
import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
import time
from datetime import datetime
from typing import Annotated, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Body, Request, UploadFile, File, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field

from app.core import project_schema
from app.core.test_case import TestCase, SSHConfig, SSHStatus, WorkspaceConfig, AIConfig, CleanupConfig
from app.core.execution_state import ExecutionTask
from app.core.ssh_manager import SSHManager
from app.core.config_store import ConfigStore, AIProfileStore, AIProfileEntry
from app.core.command_parser import CommandParser, CommandStep

router = APIRouter()
logger = logging.getLogger(__name__)

# AI 配置使用全局 ConfigStore，所有 session 共享同一份配置
# （区别于 SSH/workspace 等 per-session 配置）
_global_config_store = ConfigStore(base_dir="runtime")
# AI 配置方案（多套配置的快照，激活时写回 ai_config）
_ai_profile_store = AIProfileStore(base_dir="runtime")


class ExecuteRequest(BaseModel):
    """执行请求，可指定待执行用例列表（case_key 唯一标识）。"""
    case_ids: List[str] = []  # 兼容旧逻辑，实际传的是 case_key
    # 测试项目外壳：给定则本次执行的记录归属该项目；空则沿用会话已绑定项目
    project_id: str = ""


class CommandPreviewRequest(BaseModel):
    """命令预览请求；case_keys 为空时预览当前所有已选用例。"""
    case_keys: List[str] = []


class StepPreviewRequest(BaseModel):
    """步骤文本预览请求；用于说明书示例，不依赖已上传的用例。"""
    test_steps: str = ""


class TestCaseContent(BaseModel):
    """前端当前展示的用例定义字段；导出下载副本前先同步到会话。"""
    case_key: str = ""
    case_id: str = ""
    test_type: Optional[str] = None
    requirement_id: Optional[str] = None
    design_method: Optional[str] = None
    description: Optional[str] = None
    prerequisites: Optional[str] = None
    test_steps: Optional[str] = None
    expected_result: Optional[str] = None
    priority: Optional[str] = None


class TestCaseExportRequest(BaseModel):
    """下载测试用例请求：携带前端当前展示的用例定义字段。"""
    cases: List[TestCaseContent] = Field(default_factory=list)


class CaseUpdateRequest(BaseModel):
    """更新单条用例字段；支持测试状态、测试步骤、预期结果、实际结果、
    执行日志与手动高亮行。"""
    case_key: str = ""
    case_id: str = ""
    # 修改后的用例编号（case_id 仍作为查找键使用，避免与 case_key 混淆）
    new_case_id: Optional[str] = None
    # 用例描述
    description: Optional[str] = None
    # 手动编辑的测试状态（Pass / Fail / NT / NA / BLOCK / Review）
    status: Optional[str] = None
    test_steps: Optional[str] = None
    expected_result: Optional[str] = None
    # 「实际结果」表格单元格中展示的判定文本（写回 BUG 列内容）
    result_text: Optional[str] = None
    # 编辑器中的执行日志文本（写回备注日志段与日志文件）
    log_text: Optional[str] = None
    # 用户在日志弹窗中手动选择的高亮行；非空时覆盖 AI 证据
    # contents 用于下载日志图片高亮，lines 为按行号选择的行标识
    manual_evidence: Optional[List[str]] = None
    manual_evidence_lines: Optional[List[str]] = None
    manual_evidence_mode: Optional[str] = None


# 手动编辑测试状态时接受的输入 → 工作簿 / 前端统一使用的标准写法。
# 字母状态不区分大小写，同时兼容中文输入与「待确认」。
CASE_STATUS_ALIASES: Dict[str, str] = {
    "pass": "Pass",
    "通过": "Pass",
    "fail": "Fail",
    "失败": "Fail",
    "nt": "NT",
    "未测试": "NT",
    "na": "NA",
    "不适用": "NA",
    "block": "BLOCK",
    "阻塞": "BLOCK",
    "review": "Review",
    "need_review": "Review",
    "待确认": "Review",
}


def normalize_case_status(value: Optional[str]) -> str:
    """把手动编辑的状态输入归一化为工作簿使用的标准写法。

    无效值返回空串，由调用方转成 400，避免把任意文本写进结果列。
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    return CASE_STATUS_ALIASES.get(raw.lower(), "")


class RestoreCaseTerminalLog(BaseModel):
    """日志草稿中的单个终端日志。"""
    label: str = ""
    content: str = ""


class RestoreCaseLogItem(BaseModel):
    """日志草稿箱中的单条用例日志。"""
    case_key: str = ""
    case_id: str = ""
    # 用例描述：旧版导出文本没有 case_key 时，用于区分重复的 case_id
    description: str = ""
    log_text: str = ""
    remarks: str = ""
    status: str = ""
    actual_result: str = ""
    judgment: str = ""
    ai_evidence: List[str] = Field(default_factory=list)
    # 用户手动选择的高亮行；缺省时保留会话里已有的选择
    manual_evidence: Optional[List[str]] = None
    manual_evidence_lines: Optional[List[str]] = None
    manual_evidence_mode: Optional[str] = None
    # 按终端分开的日志（与板端日志系统同一存储格式）
    terminals: List[RestoreCaseTerminalLog] = Field(default_factory=list)
    # 该用例本次执行耗时（秒）；旧草稿没有该字段时保留会话原值
    duration_seconds: Optional[float] = None


class RestoreCaseLogsRequest(BaseModel):
    """恢复执行日志草稿请求。"""
    cases: List[RestoreCaseLogItem] = Field(default_factory=list)


@router.post("/excel/upload")
async def upload_excel(
    request: Request,
    file: UploadFile = File(...),
    project_id: str = Query("", description="绑定到项目外壳；空 = 临时会话"),
    version: str = Query("", description="存入项目的用例版本；空 = auto"),
):
    """上传 Excel 用例文件"""
    session = request.state.session
    # 用 basename 清洗文件名，避免路径穿越
    safe_name = os.path.basename(file.filename or "upload.xlsx")
    if not safe_name:
        safe_name = "upload.xlsx"
    file_path = os.path.join("uploads", session.session_id, safe_name)
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    # 加载用例
    from app.core.excel_handler import ExcelHandler
    handler = ExcelHandler()
    cases = handler.load(file_path)
    session.test_cases = [c.model_dump() for c in cases]
    session.excel_path = file_path
    # 同步 Excel 中的 BugList统计 页，供前端 BugList 页签展示
    session.bug_list = list(handler.bug_list)
    session.bug_sheet = handler.bug_sheet_name

    # 绑定项目外壳：用例落盘到项目版本目录 + 记录 session 归属
    saved_version = ""
    if project_id:
        from app.core import creator_store
        try:
            if not version:
                version = creator_store.next_case_version(project_id)
            creator_store.save_test_cases(project_id, session.test_cases, version=version)
            creator_store.save_case_excel(project_id, version, safe_name, content)
            session.project_id = project_id
            saved_version = version
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    ordered_sheets = []
    seen = set()
    for c in cases:
        if c.source_sheet and c.source_sheet not in seen:
            ordered_sheets.append(c.source_sheet)
            seen.add(c.source_sheet)

    # 异步触发步骤预解析（不阻塞上传响应）
    try:
        ai_config = _global_config_store.load(
            "ai_config",
            AIConfig, AIConfig(),
        )
        if ai_config.ai_enabled and ai_config.ai_auto_parse_steps:
            # 重新上传时取消上一次尚未完成的解析任务，避免结果串扰
            old_task = getattr(session, "ai_parse_task", None)
            if old_task and not old_task.done():
                old_task.cancel()
            session.ai_parse_task = asyncio.create_task(_async_ai_parse_steps(session))
    except Exception:
        pass  # 异步解析失败不影响上传响应

    return {
        "message": "上传成功",
        "case_count": len(cases),
        "sheets": ordered_sheets,
        "bug_sheet": session.bug_sheet,
        "project_id": project_id or "",
        "version": saved_version,
        "bug_list": session.bug_list,
    }


# 规则解析可执行步骤的 kind 集合（无需 AI 介入即可判定）
_RULE_EXECUTABLE_KINDS = {"command", "cd", "nvsipl_input", "enter_dir"}


def _rule_parse_steps(step_text: str) -> Optional[dict]:
    """规则先行：用 CommandParser 解析测试步骤文本。

    若规则已能解出至少 1 条可执行命令（command/cd/nvsipl_input/enter_dir），
    则直接返回与 AI parse_steps 同构的结果，跳过 AI 调用。
    观察类/确认类步骤规则会标为 skip，这与 AI 的处理一致，无需 AI 介入。
    返回 None 表示规则未解出任何可执行命令，仍需调用 AI。
    """
    if not step_text or not step_text.strip():
        return None
    try:
        csteps: list[CommandStep] = CommandParser.parse(step_text)
    except Exception:
        return None
    if not csteps:
        return None

    total = len(csteps)
    parsed = []
    for cs in csteps:
        kind = cs.kind if cs.kind in {"command", "cd", "nvsipl_input", "manual", "skip"} else "skip"
        parsed.append({
            "command": cs.command or "",
            "description": cs.description or "",
            "kind": kind,
            "terminal": cs.terminal or "主终端",
            "confidence": 1.0 if kind in _RULE_EXECUTABLE_KINDS else 0.5,
            "step_num": cs.step_num or 0,
        })

    executable = sum(1 for s in parsed if s["kind"] in _RULE_EXECUTABLE_KINDS)
    # 至少 1 条可执行命令即采用规则结果——观察/确认步骤规则标 skip 与 AI 一致
    if executable == 0:
        return None

    return {
        "parsed_steps": parsed,
        "total": total,
        "ai_recognized": executable,
        "_source": "rule",
    }


async def _async_ai_parse_steps(session):
    """上传后异步触发步骤解析（不阻塞上传响应）。

    规则先行，仅规则完全解不出可执行命令时才调用 AI 兜底。
    执行测试启动时会取消该后台任务（见 start_execution），避免执行期间继续调用步骤解析。
    """
    try:
        service = _get_ai_service(session)
        if not service.enabled:
            return

        cases = _get_cases_as_objects(session)
        if not cases:
            return

        if not hasattr(session, 'ai_parsed_steps'):
            session.ai_parsed_steps = {}

        total = len(cases)
        success = 0
        failed = 0
        rule_hit = 0  # 规则先行命中数（未调 AI）

        await session.ws_manager.broadcast({
            "type": "ai_parse_progress",
            "current": 0,
            "total": total,
            "message": "步骤解析开始（规则先行 + AI 兜底）...",
        })

        # ---- 第一遍：规则先行 + 步骤文本去重 ----
        # 对每条用例先用 CommandParser 规则解析；命中即直接采用，不调 AI。
        # 剩余用例按 test_steps 文本去重，相同文本只调一次 AI，结果广播给所有同文用例。
        pending_ai: list[tuple[int, str, TestCase]] = []  # (原始序号, case_key, case)
        text_to_keys: dict[str, list[str]] = {}  # 去重后的步骤文本 → 需要回填的 case_key 列表

        for i, case in enumerate(cases):
            if not case.test_steps or not case.test_steps.strip():
                continue
            case_key = case.case_key or f"{case.source_sheet}:{case.row_number}:{case.case_id}"

            # 规则先行
            rule_result = _rule_parse_steps(case.test_steps)
            if rule_result is not None:
                session.ai_parsed_steps[case_key] = rule_result["parsed_steps"]
                success += 1
                rule_hit += 1
                continue

            # 规则未解出，加入 AI 待解析队列（按文本去重）
            pending_ai.append((i, case_key, case))
            text_to_keys.setdefault(case.test_steps, []).append(case_key)

        # ---- 第二遍：对剩余用例并发调 AI（限流 + 去重） ----
        # 仅对去重后的唯一文本发起 AI 调用；相同文本的结果复用。
        unique_texts = list(text_to_keys.keys())
        sem = asyncio.Semaphore(5)  # 限制 5 并发，避免 API 限流

        async def _parse_one(text: str, context: str) -> Optional[dict]:
            async with sem:
                if session.is_running:
                    return {"_cancelled": True}
                return await service.parse_steps(step_text=text, context=context)

        # 执行已启动 → 在发起 AI 前再检查一次
        if session.is_running and unique_texts:
            await session.ws_manager.broadcast({
                "type": "ai_parse_complete",
                "success": success,
                "failed": failed,
                "total": total,
                "message": f"步骤解析中断（执行已启动）：规则 {rule_hit}，AI {success - rule_hit}/{len(unique_texts)}",
            })
            return

        if unique_texts:
            # 为每个唯一文本取一个代表性 context（用第一条对应用例的 description）
            tasks = []
            for text in unique_texts:
                rep_key = text_to_keys[text][0]
                rep_case = next(c for _, _, c in pending_ai if (c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}") == rep_key)
                tasks.append(_parse_one(text, rep_case.description))
            ai_results = await asyncio.gather(*tasks, return_exceptions=True)

            for text, res in zip(unique_texts, ai_results):
                keys = text_to_keys[text]
                if isinstance(res, Exception) or not res or "_error" in res or res.get("_cancelled"):
                    failed += len(keys)
                    continue
                parsed = res.get("parsed_steps", [])
                ai_recognized = res.get("ai_recognized", 0)
                for ck in keys:
                    session.ai_parsed_steps[ck] = parsed
                    success += 1
                    await session.ws_manager.broadcast({
                        "type": "ai_parse_case_done",
                        "case_key": ck,
                        "ai_recognized": ai_recognized,
                    })

            # 进度：规则命中的 + AI 已处理
            done = rule_hit + sum(1 for r in ai_results if not isinstance(r, Exception) and r and "_error" not in r)
            await session.ws_manager.broadcast({
                "type": "ai_parse_progress",
                "current": total,
                "total": total,
                "message": f"已解析 {done}/{total}（规则 {rule_hit}）",
            })

        await session.ws_manager.broadcast({
            "type": "ai_parse_complete",
            "success": success,
            "failed": failed,
            "total": total,
            "message": f"步骤解析完成：规则命中 {rule_hit}，AI {success - rule_hit}，失败 {failed}",
        })
    except asyncio.CancelledError:
        # 执行测试启动时取消了上传后的步骤解析任务
        try:
            await session.ws_manager.broadcast({
                "type": "ai_parse_complete",
                "success": len(getattr(session, "ai_parsed_steps", {}) or {}),
                "failed": 0,
                "total": len(getattr(session, "test_cases", []) or []),
                "message": "步骤解析已中断（执行已启动）",
            })
        except Exception:
            pass
        raise
    except Exception:
        # 异步任务失败不影响主流程
        pass


@router.get("/cases")
async def get_cases(request: Request, sheet: str = None):
    """获取用例列表"""
    session = request.state.session
    cases = session.test_cases
    if sheet:
        cases = [c for c in cases if c.get("source_sheet") == sheet]
    return cases


@router.get("/buglist")
async def get_bug_list(request: Request):
    """获取上传 Excel 中 BugList统计 页的内容（与工作簿保持同步）"""
    session = request.state.session
    return {
        "bug_sheet": session.bug_sheet,
        "bug_list": session.bug_list,
    }


@router.get("/projects")
async def list_test_projects():
    """列出测试类型项目（软件测试模块的项目外壳）。"""
    from app.core import creator_store
    return creator_store.list_projects(project_type="test")


@router.get("/projects/summary")
async def list_projects_summary():
    """统一项目汇总列表：每项含六阶段状态、覆盖率与最近执行时间。"""
    from app.core import creator_store, link_store, stage_status, trace_uml

    items = []
    for summary in creator_store.list_all_projects():
        pid = summary["project_id"]
        project = creator_store.get_project(pid)
        if not project:
            continue
        links = link_store.list_links(pid)
        try:
            status = stage_status.compute_stage_status(project, links=links)
        except Exception:
            status = {"stages": {}, "overall": {}}
        try:
            coverage = trace_uml.build_trace_model(project, links=links).get("coverage", {})
        except Exception:
            coverage = {}
        last_run_at = ""
        last_run_id = ""
        try:
            from app.core.history_store import get_history_store
            runs, _total = get_history_store().list_runs(limit=1, project_id=pid)
            if runs:
                last_run_at = runs[0].get("started_at", "") or ""
                last_run_id = runs[0].get("run_id", "") or ""
        except Exception:
            pass
        items.append({
            **summary,
            "stages": status.get("stages", {}),
            "overall": status.get("overall", {}),
            "coverage": coverage,
            "last_run_at": last_run_at,
            "last_run_id": last_run_id,
        })
    return {"projects": items}


class CreateTestProjectRequest(BaseModel):
    name: str
    profile: str = ""
    board: str = ""
    project_code: str = ""
    platform: str = ""
    scope: Optional[dict] = None
    trace_policy: str = "loose"
    type: str = ""


@router.post("/projects")
async def create_test_project(req: CreateTestProjectRequest):
    """创建项目；扩展支持 project_code / platform / scope / trace_policy。

    带平台或 scope 时创建 unified 项目（统一项目实体）；否则保持旧的 test 类型行为。
    """
    from app.core import creator_store, platform_store, project_schema as ps

    if not (req.name or "").strip():
        raise HTTPException(status_code=400, detail="项目名称不能为空")
    platform_payload: dict = {}
    if req.platform:
        platform = platform_store.get_platform(req.platform.strip())
        if not platform:
            raise HTTPException(status_code=404, detail=f"平台模板不存在: {req.platform}")
        platform_payload = platform
    scope = req.scope
    if scope is not None:
        errors = ps.validate_scope(scope)
        if errors:
            raise HTTPException(status_code=400, detail="；".join(errors))
    errors = ps.validate_trace_policy(req.trace_policy)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))

    unified = bool(req.platform or scope is not None or req.project_code or req.trace_policy != "loose")
    if unified:
        test_block: dict = {}
        if platform_payload:
            test_block["criteria"] = platform_store.project_criteria_from_platform(platform_payload)
            test_block["platform"] = req.platform.strip()
        if req.profile:
            test_block["profile"] = req.profile.strip()
        if req.board:
            test_block["board"] = req.board.strip()
        project = creator_store.create_project(
            req.name.strip(),
            project_type="unified",
            test=test_block,
            scope=scope if scope is not None else ps.default_scope(),
            project_code=req.project_code,
            platform=req.platform,
            trace_policy=req.trace_policy,
        )
        if req.platform:
            project.setdefault("test", {})["platform"] = req.platform.strip()
            creator_store.save_project(project)
        return project

    project = creator_store.create_project(req.name.strip(), project_type="test")
    if req.profile or req.board:
        test_block = project.setdefault("test", {})
        if req.profile:
            test_block["profile"] = req.profile.strip()
        if req.board:
            test_block["board"] = req.board.strip()
        creator_store.save_project(project)
    return project


@router.delete("/projects/{project_id}")
async def delete_test_project(project_id: str):
    """删除测试项目（项目实体与其他模块共享）。"""
    from app.core import creator_store
    if not creator_store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    creator_store.delete_project(project_id)
    return {"message": "已删除"}


@router.get("/projects/current")
async def get_current_project(request: Request):
    """返回当前 session 绑定的测试项目。

    用例版本加载、上传落盘、打开项目都会把绑定记在 session 里；
    前端刷新后靠这个接口恢复绑定，不依赖浏览器本地快照。
    """
    from app.core import creator_store

    session = request.state.session
    project_id = getattr(session, "project_id", "") or ""
    if not project_id:
        return {"project_id": "", "name": "", "case_version": ""}
    project = creator_store.get_project(project_id) or {}
    return {
        "project_id": project_id,
        # 项目可能已被删除，此时只剩一个悬空 ID，name 为空由前端降级展示
        "name": project.get("name", "") or "",
        "case_version": getattr(session, "case_version", "") or "",
    }


# 注意：必须放在 /projects/{project_id} 之前，否则 "current" 会被当成项目 ID
@router.get("/projects/{project_id}")
async def get_test_project(project_id: str):
    """读取测试项目详情（含 test 块的 profile / 用例版本）。"""
    from app.core import creator_store
    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    return project


@router.put("/projects/{project_id}/profile")
async def update_test_project_profile(request: Request, project_id: str, payload: dict):
    """更新项目的 profile / board 设置，并返回该 profile 的解析结果摘要。"""
    from app.core import creator_store
    from app.core import test_profile

    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    if "test" not in project_schema.project_capabilities(project):
        raise HTTPException(status_code=400, detail="项目不是测试类型")

    test_block = project.setdefault("test", {})
    if "profile" in payload:
        test_block["profile"] = str(payload.get("profile") or "").strip()
    if "board" in payload:
        test_block["board"] = str(payload.get("board") or "").strip()
    creator_store.save_project(project)

    resolved = test_profile.load_profile(test_block.get("profile", ""))
    return {
        "message": "已保存",
        "test": test_block,
        "resolved_profile": {
            "name": resolved.get("name", "defaults"),
            "criterion_mapping": resolved.get("criterion_mapping", {}),
        },
    }


@router.get("/projects/{project_id}/criteria")
async def get_project_criteria(project_id: str):
    """读项目的内联判据配置（界面表单填的那份）+ 合并后的生效结果。"""
    from app.core import creator_store, profile_schema, test_profile

    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    if "test" not in project_schema.project_capabilities(project):
        raise HTTPException(status_code=400, detail="项目不是测试类型")

    criteria = (project.get("test") or {}).get("criteria") or {}
    resolved = test_profile.load_profile(profile_schema.project_criteria_ref(project))
    return {
        "criteria": criteria,
        "resolved": resolved,
        "gate_mode": test_profile.oracle_gate_mode(resolved),
        "source": "inline" if criteria else "file",
    }


@router.put("/projects/{project_id}/criteria")
async def update_project_criteria(project_id: str, payload: dict):
    """保存项目的内联判据配置（整体替换，空 dict = 回到 defaults 原有规则）。"""
    from app.core import creator_store, profile_schema, test_profile

    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    if "test" not in project_schema.project_capabilities(project):
        raise HTTPException(status_code=400, detail="项目不是测试类型")

    criteria = payload.get("criteria", payload)
    if criteria is None:
        criteria = {}
    if not isinstance(criteria, dict):
        raise HTTPException(status_code=400, detail="criteria 必须是对象")

    # 只接受能识别出来的形状：解析不了就直接拒绝，避免把垃圾写进项目文件
    try:
        resolved = test_profile.load_profile(criteria)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"判据配置无法解析：{exc}")

    test_block = project.setdefault("test", {})
    test_block["criteria"] = criteria
    creator_store.save_project(project)
    return {
        "message": "已保存",
        "criteria": criteria,
        "resolved": resolved,
        "gate_mode": test_profile.oracle_gate_mode(resolved),
    }


@router.get("/projects/{project_id}/case-versions")
async def list_project_case_versions(project_id: str):
    """列出项目的用例版本。"""
    from app.core import creator_store
    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    test_block = project.get("test") or {}
    return {
        "versions": creator_store.list_case_versions(project_id),
        "active": test_block.get("active_case_version", ""),
    }


@router.get("/projects/current")
async def get_current_project(request: Request):
    """返回当前 session 绑定的测试项目。

    用例版本加载、上传落盘、打开项目都会把绑定记在 session 里；
    前端刷新后靠这个接口恢复绑定，不依赖浏览器本地快照。
    """
    from app.core import creator_store

    session = request.state.session
    project_id = getattr(session, "project_id", "") or ""
    if not project_id:
        return {"project_id": "", "name": "", "case_version": ""}
    project = creator_store.get_project(project_id) or {}
    return {
        "project_id": project_id,
        # 项目可能已被删除，此时只剩一个悬空 ID，name 为空由前端降级展示
        "name": project.get("name", "") or "",
        "case_version": getattr(session, "case_version", "") or "",
    }


@router.delete("/projects/{project_id}/case-versions/{version}")
async def delete_project_case_version(project_id: str, version: str):
    """删除项目的某个用例版本。active 版本不可删（需先切到别的版本）。"""
    from app.core import creator_store
    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    try:
        info = creator_store.delete_case_version(project_id, version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"message": "已删除用例版本", **info}


@router.post("/cases/load-from-project")
async def load_cases_from_project(
    request: Request,
    project_id: str = Query(..., min_length=1),
    version: str = Query("", description="空 = 项目 active_case_version"),
    set_active: bool = Query(True, description="加载的同时把该版本设为项目生效版本"),
):
    """把项目里保存的用例加载到当前 session。

    set_active=True 时（默认）加载后该版本即成为项目的 active_case_version，
    这样"当前会话加载的版本"和"项目生效版本"始终一致，项目页只有一个高亮。
    """
    from app.core import creator_store

    session = request.state.session
    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    if "test" not in project_schema.project_capabilities(project):
        raise HTTPException(status_code=400, detail="项目不是测试类型")

    cases = creator_store.load_test_cases(project_id, version)
    if not cases:
        raise HTTPException(status_code=404, detail="该项目没有可加载的用例版本")

    used = version or (project.get("test") or {}).get("active_case_version", "")
    if set_active and used:
        try:
            creator_store.set_active_case_version(project_id, used)
        except (ValueError, FileNotFoundError) as exc:
            # 加载本身已经成功，切 active 失败只记日志，不阻断
            logger.warning("切换生效版本失败 project=%s version=%s: %s", project_id, used, exc)

    session.test_cases = cases
    session.project_id = project_id
    session.case_version = used

    ordered_sheets, seen = [], set()
    for c in cases:
        s = c.get("source_sheet")
        if s and s not in seen:
            ordered_sheets.append(s)
            seen.add(s)

    return {
        "message": "加载成功",
        "case_count": len(cases),
        "sheets": ordered_sheets,
        "project_id": project_id,
        "version": used,
        "active_version": (creator_store.get_project(project_id) or {}).get("test", {}).get("active_case_version", ""),
    }


@router.post("/cases/save-to-project")
async def save_cases_to_project(
    request: Request,
    project_id: str = Query(..., min_length=1),
    version: str = Query("", description="空则自动递增为 vN"),
):
    """把当前 session 的用例存入项目（新版本或覆盖指定版本）。"""
    from app.core import creator_store

    session = request.state.session
    if not session.test_cases:
        raise HTTPException(status_code=400, detail="当前没有可保存的用例")

    try:
        if not version:
            version = creator_store.next_case_version(project_id)
        info = creator_store.save_test_cases(project_id, session.test_cases, version=version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    session.project_id = project_id
    session.case_version = info.get("version", "") or session.case_version
    return {"message": "已保存到项目", **info}


@router.post("/cases/preview-commands")
async def preview_case_commands(request: Request, payload: Optional[CommandPreviewRequest] = None):
    """预览用例将要下发到远端的命令（不执行、不连接 SSH）。

    - 传 case_keys：预览指定用例
    - 不传：预览当前所有已选用例
    """
    session = request.state.session
    if not session.test_cases:
        raise HTTPException(status_code=400, detail="请先上传用例文件")

    from dataclasses import fields
    from app.core.executor_adapter import ExecutorAdapter

    requested = [k for k in (payload.case_keys if payload else []) if k]
    requested_set = set(requested)
    targets = []
    for c in session.test_cases:
        case_key = c.get("case_key") or (
            f"{c.get('source_sheet', '')}:{c.get('row_number', '')}:{c.get('case_id', '')}"
        )
        if requested_set:
            if case_key in requested_set or c.get("case_id") in requested_set:
                targets.append(c)
        elif c.get("selected"):
            targets.append(c)

    if not targets:
        detail = "未找到要预览的用例" if requested_set else "请先选择要执行的用例"
        raise HTTPException(status_code=400, detail=detail)

    valid_fields = {f.name for f in fields(TestCase)}
    # 预览不需要 SSH 连接；仅借用工作区配置做路径覆盖展示
    previewer = ExecutorAdapter(None, None, workspace=session.workspace)
    ai_parsed = getattr(session, "ai_parsed_steps", {}) or {}

    results = []
    for c in targets:
        case = TestCase(**{k: v for k, v in c.items() if k in valid_fields})
        try:
            results.append(previewer.preview_commands(case, ai_parsed))
        except Exception as exc:
            results.append({
                "case_id": c.get("case_id", ""),
                "case_key": c.get("case_key", ""),
                "description": c.get("description", ""),
                "error": f"解析失败: {exc}",
                "steps": [],
                "prerequisites": [],
                "notes": [],
            })
    return {"cases": results}


@router.post("/steps/preview-commands")
async def preview_step_commands(request: Request, payload: StepPreviewRequest):
    """预览一段原始步骤文本将要下发到远端的命令（不执行、不连接 SSH）。

    供说明书页面与规则弹窗的示例使用，不要求先上传用例文件。
    """
    from app.core.executor_adapter import ExecutorAdapter

    session = request.state.session
    previewer = ExecutorAdapter(None, None, workspace=session.workspace)
    case = TestCase(
        case_id="示例",
        case_key="example",
        test_steps=payload.test_steps or "",
    )
    return previewer.preview_commands(case)


@router.get("/logs/content")
async def get_log_content(request: Request, path: str = "", run_id: str = "", case_key: str = ""):
    """读取单条用例的实际执行日志。

    优先使用显式传入的 path；否则按 case_key 从当前会话或历史记录中查找。
    仅允许读取后端日志根目录（``runtime/case_logs``）与历史 ``logs/`` 下的文件。
    """
    session = request.state.session
    log_path = (path or "").strip()

    if not log_path and case_key:
        for c in session.test_cases:
            if c.get("case_key") == case_key or c.get("case_id") == case_key:
                log_path = (c.get("log_file") or "").strip()
                break
        if not log_path and run_id:
            from app.core.history_store import get_history_store
            for row in get_history_store().get_run_results(run_id):
                if row.get("case_key") == case_key or row.get("case_id") == case_key:
                    log_path = (row.get("log_file") or "").strip()
                    break

    if not log_path:
        raise HTTPException(status_code=404, detail="该用例暂无可查看的执行日志")

    resolved = _safe_log_path(log_path)
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="日志文件不存在（可能已被清理）")

    from app.core.terminal_log import strip_ansi_sequences

    with open(resolved, "r", encoding="utf-8", errors="replace") as f:
        # 旧日志可能带 ESC[?2004l 等终端控制序列，返回前统一剔除
        content = strip_ansi_sequences(f.read())

    return {"path": log_path, "content": content}


def _resolve_log_file(session, path: str = "", run_id: str = "", case_key: str = "") -> str:
    """按 path / 当前会话 case_key / 历史 run_id 定位用例日志文件。"""
    log_path = (path or "").strip()
    if log_path:
        return log_path
    if not case_key:
        return ""
    for c in session.test_cases:
        if c.get("case_key") == case_key or c.get("case_id") == case_key:
            log_path = (c.get("log_file") or "").strip()
            break
    if not log_path and run_id:
        from app.core.history_store import get_history_store
        for row in get_history_store().get_run_results(run_id):
            if row.get("case_key") == case_key or row.get("case_id") == case_key:
                log_path = (row.get("log_file") or "").strip()
                break
    return log_path


def _log_path_allowed(path: str) -> bool:
    """路径是否位于允许的日志目录（后端日志根目录或历史 ``logs/``）之内。"""
    from app.core.log_store import allowed_log_roots

    resolved = os.path.abspath(path)
    for root in allowed_log_roots():
        if resolved == root or resolved.startswith(root + os.sep):
            return True
    return False


def _safe_log_path(path: str) -> str:
    """只允许访问日志目录（后端日志根目录 / 历史 ``logs/``）下的文件，返回绝对路径。"""
    resolved = os.path.abspath(path)
    if not _log_path_allowed(resolved):
        raise HTTPException(status_code=400, detail="非法日志路径")
    return resolved


def _session_workbook_name(session, workbook: str = "") -> str:
    """当前测试用例名称（用于后端图片 / 日志目录分层）。

    优先取请求显式传入的文件名（历史记录页用执行记录里的 ``excel_filename``），
    其次取当前会话上传的 Excel 文件名，最后退回项目 ID / 未命名用例。
    """
    provided = workbook.strip() if isinstance(workbook, str) else ""
    if provided:
        return os.path.basename(provided.replace("\\", "/"))
    excel_path = getattr(session, "excel_path", "") or ""
    if excel_path:
        return os.path.basename(str(excel_path).replace("\\", "/"))
    project_id = getattr(session, "project_id", "") or ""
    if project_id:
        return str(project_id)
    return "未命名用例"


def _session_project_id(session, project_id: str = "") -> str:
    """本次请求归属的项目 ID：显式参数优先，否则取 session 绑定的项目。"""
    explicit = str(project_id or "").strip() if isinstance(project_id, str) else ""
    if explicit:
        return explicit
    return str(getattr(session, "project_id", "") or "").strip()


def _session_log_base(session, request=None, workbook: str = "",
                      project_id: str = "", use_project: bool = True) -> str:
    """当前请求对应的日志基目录。

    绑定项目时为 ``<项目目录>/case_logs/<前端 IP>/<测试用例名称>``；
    未绑定项目 / 旧数据为全局 ``runtime/case_logs/<前端 IP>/<测试用例名称>``。
    前端 IP 由中间件写入 ``session.client_ip``，直接调用接口时从 request 头 / client 兜底解析。
    """
    from app.core.image_store import resolve_client_ip
    from app.core.log_store import log_base_dir

    client_ip = resolve_client_ip(request) if request is not None else ""
    if not client_ip:
        client_ip = str(getattr(session, "client_ip", "") or "")
    if request is not None and client_ip:
        try:
            session.client_ip = client_ip
        except Exception:
            pass
    pid = _session_project_id(session, project_id) if use_project else ""
    return log_base_dir(client_ip, _session_workbook_name(session, workbook), project_id=pid)


def _session_execution_log_roots(
    session, request=None, workbook: str = "", project_id: str = ""
) -> list[str]:
    """执行过程日志的读取目录：项目目录 / 旧全局归档目录 / 历史 ``logs/execution``。"""
    from app.core.execution_log import EXECUTION_LOG_DIR, archive_execution_log_dir
    from app.core.log_store import execution_log_dir

    roots: list[str] = []
    pid = _session_project_id(session, project_id)
    log_base = _session_log_base(session, request, workbook, project_id)
    if pid:
        project_dir = execution_log_dir(log_base)
        if project_dir:
            roots.append(project_dir)
        legacy_archive = execution_log_dir(
            _session_log_base(session, request, workbook, use_project=False)
        )
        if legacy_archive:
            roots.append(legacy_archive)
    else:
        archive_dir = archive_execution_log_dir(
            getattr(session, "workspace", None), log_base
        )
        if archive_dir:
            roots.append(archive_dir)
    roots.append(EXECUTION_LOG_DIR)
    unique: list[str] = []
    seen: set[str] = set()
    for root in roots:
        key = os.path.abspath(root)
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _session_execution_log_write_root(session, log_base: str) -> str:
    """本次执行过程日志的写入目录。

    绑定项目时直接写入项目的 ``case_logs/<IP>/<用例名>/执行日志``（随项目保留）；
    未绑定项目时沿用工作区归档开关语义（开启写归档目录，否则 ``logs/execution``）。
    """
    from app.core.execution_log import archive_execution_log_dir
    from app.core.log_store import execution_log_dir

    if _session_project_id(session):
        target = execution_log_dir(log_base)
        if target:
            return target
    return archive_execution_log_dir(getattr(session, "workspace", None), log_base)


def _session_case_log_dir(session) -> str:
    """执行器按用例落盘的原始日志目录：项目会话落项目目录，其它沿用 logs/<session>。"""
    pid = _session_project_id(session)
    if pid:
        try:
            from app.core import creator_store

            if creator_store.project_exists(pid):
                return os.path.join(
                    creator_store.project_logs_dir(pid), session.session_id
                )
        except Exception:
            pass
    return f"logs/{session.session_id}"


def _resolve_case_log_dir(
    session, request, case_id: str, source_sheet: str = "",
    workbook: str = "", project_id: str = "",
) -> tuple[str, str]:
    """按当前请求解析出某条用例在后端服务器上的日志目录（项目目录找不到时回退旧全局目录）。"""
    from app.core.log_store import resolve_case_log_dir

    case_id = (case_id or "").strip()
    if not case_id:
        return "", "none"
    base = _session_log_base(session, request, workbook, project_id)
    result = resolve_case_log_dir(base, case_id, source_sheet)
    if result[1] == "none" and _session_project_id(session, project_id):
        legacy_base = _session_log_base(session, request, workbook, use_project=False)
        legacy_result = resolve_case_log_dir(legacy_base, case_id, source_sheet)
        if legacy_result[1] != "none":
            return legacy_result
    return result


def _find_case_dir_by_log_file(
    session, request, log_path: str = "", workbook: str = "",
    project_id: str = "",
) -> tuple[str, str]:
    """按用例日志路径（``.../<Sheet>/<case_id>/<时间>/<时间>.log``）反查所在目录。

    返回 ``(用例目录, 布局)``；无法从路径解析（如历史 ``logs/`` 日志）时返回 ``("", "none")``，
    调用方再回退到按 case_id / Sheet 查询。
    """
    path = (log_path or "").strip()
    if not path:
        return "", "none"
    resolved = os.path.abspath(path)
    parent = os.path.dirname(resolved)          # 时间子文件夹
    case_dir = os.path.dirname(parent)          # <Sheet>/<case_id> 或 <case_id>
    if not os.path.isdir(parent) or not os.path.isdir(case_dir):
        return "", "none"
    # 只允许访问当前「前端 IP + 测试用例名称」日志基目录（项目目录 / 旧全局目录）下的用例目录，
    # 避免通过路径参数读到其它前端、其它测试用例或其它项目的日志
    bases: list[str] = []
    if _session_project_id(session, project_id):
        bases.append(_session_log_base(session, request, workbook, project_id))
    bases.append(_session_log_base(session, request, workbook, use_project=False))
    case_abs = os.path.abspath(case_dir)
    for base in bases:
        try:
            base_abs = os.path.abspath(base)
        except Exception:
            continue
        if base_abs and case_abs.startswith(base_abs + os.sep):
            return case_abs, "sheet"
    return "", "none"


@router.get("/logs/terminals/live")
async def get_live_terminal_logs(request: Request):
    """读取当前执行任务的多终端实时日志快照。

    页面中途打开、WebSocket 断线重连后，用该接口补齐已产生的板端输出。
    """
    session = request.state.session
    executor = session.executor
    if executor is None or not hasattr(executor, "live_terminal_snapshot"):
        return {"running": False, "case": {}, "case_id": "", "case_key": "",
                "log_file": "", "terminals": []}
    return executor.live_terminal_snapshot()


@router.get("/logs/terminals")
async def get_terminal_logs(request: Request, path: str = "", run_id: str = "",
                            case_key: str = ""):
    """读取某个已执行用例的多终端板端日志（执行期间按终端分别落盘）。

    返回 ``terminals: [{label, content}]``；终端级日志由统一的
    ``<基名>.terminals.json`` / ``<基名>.<终端>.term.log`` 存储提供。
    没有终端级日志时，尝试从备注中的终端分段解析（日志草稿恢复的用例），
    仍为空则返回空列表，由前端回退到聚合日志。
    """
    from app.core.remarks import extract_log_section
    from app.core.terminal_log import parse_terminal_log, read_terminal_logs

    session = request.state.session
    log_path = _resolve_log_file(session, path, run_id, case_key)
    if not log_path:
        raise HTTPException(status_code=404, detail="该用例暂无可查看的板端日志")

    resolved = _safe_log_path(log_path)
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="日志文件不存在（可能已被清理）")

    from app.core.log_store import allowed_log_roots

    terminals: List[dict] = [
        {"label": label, "content": content}
        for label, content in read_terminal_logs(
            resolved, safe_root=allowed_log_roots())
    ]
    case_id = case_key
    if not case_id:
        for c in session.test_cases:
            if (c.get("log_file") or "").strip() == log_path:
                case_id = c.get("case_id", "")
                break

    matched_case = None
    for c in session.test_cases:
        if (
            (case_id and c.get("case_id") == case_id)
            or (c.get("log_file") or "").strip() == log_path
        ):
            matched_case = c
            break

    # 日志草稿恢复的用例没有终端级文件：备注中的日志已按终端分段存储，
    # 这里直接拆回各终端，保证日志弹窗仍按终端展示。
    if not terminals and matched_case is not None:
        remark_log = extract_log_section(str(matched_case.get("remarks") or ""))
        terminals = [
            {"label": label, "content": content}
            for label, content in parse_terminal_log(remark_log)
        ]

    return {
        "case_id": case_id,
        "case_key": case_key,
        "log_file": log_path,
        "terminals": terminals,
        "message": "" if terminals else "该用例没有按终端保存的板端日志",
    }


@router.get("/logs/execution")
async def list_execution_logs_endpoint(
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """列出历史执行日志（非板端原始输出）。

    工作区开启日志归档时执行过程日志落盘到 ``<日志基目录>/执行日志/``
    （日志基目录 = 日志根目录 / 前端 IP / 测试用例名称，与板端原始日志同一基目录），
    否则落在 ``logs/execution/``；两处都会列出，浏览器刷新或重连后仍可从该接口回看。
    """
    from app.core.execution_log import list_execution_logs

    session = request.state.session
    roots = _session_execution_log_roots(session, request, workbook, project_id)
    items = list_execution_logs(limit=limit, root_dirs=roots)
    return {"logs": items, "total": len(items)}


@router.get("/logs/execution/content")
async def get_execution_log_content(
    request: Request,
    path: str = "",
    run_id: str = "",
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """读取一次执行的执行日志全文（按 path 或 run_id 定位）。"""
    from app.core.execution_log import find_execution_log, read_execution_log

    session = request.state.session
    roots = _session_execution_log_roots(session, request, workbook, project_id)
    log_path = (path or "").strip() or find_execution_log(run_id, root_dirs=roots)
    if not log_path:
        raise HTTPException(status_code=404, detail="未找到对应的执行日志")

    resolved = os.path.abspath(log_path)
    allowed = []
    for root in roots:
        root_abs = os.path.abspath(root)
        allowed.append(root_abs)
    if not any(resolved == r or resolved.startswith(r + os.sep) for r in allowed):
        raise HTTPException(status_code=400, detail="非法的执行日志路径")
    if not os.path.isfile(resolved):
        raise HTTPException(status_code=404, detail="执行日志文件不存在（可能已被清理）")

    return {"path": log_path, "content": read_execution_log(resolved)}


def _collect_log_files(root: str) -> list[tuple[str, str]]:
    """递归收集 root 下所有日志文件，返回 ``[(绝对路径, zip 内相对路径)]``。"""
    collected: list[tuple[str, str]] = []
    root_abs = os.path.abspath(root)
    for dirpath, _dirnames, filenames in os.walk(root_abs):
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root_abs).replace(os.sep, "/")
            collected.append((full, rel))
    return collected


def _logs_zip_response(files: list[tuple[str, str]], zip_name: str) -> Response:
    """把日志文件列表打成 zip 响应（保留相对目录结构）。"""
    import io
    import zipfile
    from urllib.parse import quote

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for full, rel in files:
            zf.write(full, arcname=rel)
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(zip_name)}",
        "Cache-Control": "no-store",
    }
    return Response(content=buf.getvalue(), media_type="application/zip", headers=headers)


@router.get("/cases/logs/availability")
async def case_logs_availability(
    request: Request,
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """查询当前前端 + 测试用例下后端是否已保存日志（供前端决定是否展示下载入口）。"""
    session = request.state.session
    pid = _session_project_id(session, project_id)
    base = os.path.abspath(_session_log_base(session, request, workbook, project_id))
    available = os.path.isdir(base) and bool(_collect_log_files(base))
    if not available and pid:
        legacy_base = os.path.abspath(
            _session_log_base(session, request, workbook, use_project=False)
        )
        if os.path.isdir(legacy_base) and _collect_log_files(legacy_base):
            return {"available": True, "dir": legacy_base}
    return {"available": available, "dir": base}


@router.get("/cases/logs/download-all")
async def download_all_case_logs(
    request: Request,
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    scope: Annotated[str, Query(description="范围：留空=当前测试用例；client=当前前端 IP 下全部日志")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """一键下载：把当前前端在后端保存的所有日志打包为 zip。

    默认按「前端 IP + 当前测试用例名称（``workbook``，缺省取当前会话上传的
    Excel 文件名）」查找日志基目录（含每条用例的完整日志、终端日志与终端清单，
    以及本次执行的过程日志 ``执行日志/``）；传 ``scope=client`` 时打包该前端 IP
    下全部日志。zip 内保留相对目录结构。
    """
    session = request.state.session
    scope = (scope or "").strip().lower()
    pid = _session_project_id(session, project_id)
    if scope == "client":
        from app.core.image_store import client_ip_dir_name, resolve_client_ip
        from app.core.log_store import log_storage_root

        ip = resolve_client_ip(request) or str(getattr(session, "client_ip", "") or "")
        candidates = []
        if pid:
            candidates.append(os.path.join(log_storage_root(pid), client_ip_dir_name(ip)))
        candidates.append(os.path.join(log_storage_root(), client_ip_dir_name(ip)))
        base_dir = candidates[0]
        for candidate in candidates[1:]:
            if not (os.path.isdir(base_dir) and _collect_log_files(base_dir)) \
                    and os.path.isdir(candidate) and _collect_log_files(candidate):
                base_dir = candidate
        zip_stem = f"{client_ip_dir_name(ip)}_all_logs"
    else:
        base_dir = _session_log_base(session, request, workbook, project_id)
        if pid and not (os.path.isdir(base_dir) and _collect_log_files(base_dir)):
            legacy_base = _session_log_base(session, request, workbook, use_project=False)
            if os.path.isdir(legacy_base) and _collect_log_files(legacy_base):
                base_dir = legacy_base
        zip_stem = f"{image_zip_prefix(workbook, session)}_all_logs"

    base_abs = os.path.abspath(base_dir)
    files = _collect_log_files(base_abs) if os.path.isdir(base_abs) else []
    if not files:
        raise HTTPException(status_code=404, detail="后端没有可下载的日志（可能尚未执行或已被清理）")
    return _logs_zip_response(files, f"{zip_stem}.zip")


@router.get("/cases/logs/{case_id}/download")
async def download_case_logs(
    request: Request,
    case_id: str,
    sheet: Annotated[str, Query(description="用例所在 Sheet（同一 case_id 可能出现在多个 Sheet）")] = "",
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    path: Annotated[str, Query(description="可选：该用例某次执行的日志路径，用于精确定位归档目录")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """把某条用例在后端保存的日志（含各时间子文件夹与终端日志）打包为 zip 下载。"""
    session = request.state.session
    case_id = (case_id or "").strip()
    if not case_id:
        raise HTTPException(status_code=400, detail="请提供 case_id")

    local_dir = ""
    layout = "none"
    if (path or "").strip():
        local_dir, layout = _find_case_dir_by_log_file(
            session, request, path, workbook, project_id)
    if not local_dir:
        local_dir, layout = _resolve_case_log_dir(
            session, request, case_id, sheet, workbook, project_id)
    if not local_dir or not os.path.isdir(local_dir):
        raise HTTPException(status_code=404, detail="未找到该用例的日志（可能尚未执行或已被清理）")
    files = _collect_log_files(local_dir)
    if not files:
        raise HTTPException(status_code=404, detail="该用例下没有可下载的日志")
    return _logs_zip_response(files, f"{case_id}_logs.zip")


@router.get("/cases/remark")
async def get_case_remark(request: Request, path: str = "", run_id: str = "", case_key: str = ""):
    """读取单条用例的备注（AI 判定 + 执行日志），格式与下载结果备注列一致。

    - 当前会话：按 case_key（或 case_id）从 session.test_cases 构建
    - 历史记录：按 run_id + case_key 读取已保存的备注
    - 仅传 path：直接读取该日志文件作为备注内容
    """
    from app.core.remarks import build_remark_from_case, read_case_log

    session = request.state.session
    content = ""

    if case_key:
        # 历史记录优先：避免同一 case_key 被当前会话的用例覆盖
        if run_id:
            from app.core.history_store import get_history_store
            for row in get_history_store().get_run_results(run_id):
                if row.get("case_key") == case_key or row.get("case_id") == case_key:
                    content = (row.get("remarks") or "").strip()
                    if not content:
                        # 兼容旧记录：用判定依据 + 日志拼出备注
                        parts = []
                        reason = (row.get("match_reason") or "").strip()
                        log_content = read_case_log(row.get("log_file") or "")
                        if reason:
                            parts.append(reason)
                        if log_content.strip():
                            if parts:
                                parts.append("--- 执行日志 ---")
                            parts.append(log_content)
                        content = "\n".join(parts)
                    break

        if not content:
            for c in session.test_cases:
                if c.get("case_key") == case_key or c.get("case_id") == case_key:
                    content = build_remark_from_case(c)
                    break

    if not content and path:
        resolved = os.path.abspath(path)
        if _log_path_allowed(resolved):
            content = read_log_content(resolved)

    return {"content": content}


class CaseImageRef(BaseModel):
    """批量查询图片可用性时的一条用例引用。"""

    case_key: str = ""
    case_id: str = ""
    source_sheet: str = ""


def _session_image_base(session, request=None, workbook: str = "",
                        project_id: str = "", use_project: bool = True) -> str:
    """当前请求对应的图片基目录。

    绑定项目时为 ``<项目目录>/case_images/<前端 IP>/<测试用例名称>``；
    未绑定项目 / 旧数据为全局 ``runtime/case_images/<前端 IP>/<测试用例名称>``。
    前端 IP 由中间件写入 ``session.client_ip``，直接调用接口时从 request 头 / client 兜底解析。
    """
    from app.core.image_store import image_base_dir, resolve_client_ip

    client_ip = resolve_client_ip(request) if request is not None else ""
    if not client_ip:
        client_ip = str(getattr(session, "client_ip", "") or "")
    if request is not None and client_ip:
        try:
            session.client_ip = client_ip
        except Exception:
            pass
    pid = _session_project_id(session, project_id) if use_project else ""
    return image_base_dir(client_ip, _session_workbook_name(session, workbook), project_id=pid)


def _case_image_dir(base: str, case_id: str, source_sheet: str = "") -> tuple[str, str]:
    """返回 ``(图片目录绝对路径, 布局)``；基目录为空时返回 ``("", "none")``。

    目录按 Sheet 维度解析（见 ``app.core.image_store``）：新布局为
    ``<前端IP>/<测试用例名称>/<Sheet>/<case_id>``，旧布局
    ``<前端IP>/<测试用例名称>/<case_id>`` 仅在对应 Sheet 目录不存在时作为历史数据兜底。
    布局为 ``"sheet"`` / ``"legacy"`` / ``"none"``。
    """
    base = (base or "").strip()
    if not base:
        return "", "none"
    case_id = (case_id or "").strip()
    if not case_id or case_id in (".", "..") or "/" in case_id or "\\" in case_id:
        raise HTTPException(status_code=400, detail="非法的用例 ID")
    from app.core.image_store import resolve_case_image_dir

    return resolve_case_image_dir(base, case_id, source_sheet)


def _resolve_case_image_dir(
    session, request, case_id: str, source_sheet: str, workbook: str = "",
    project_id: str = "",
) -> tuple[str, str]:
    """按当前请求解析出某条用例在后端服务器上的图片目录（项目目录找不到时回退旧全局目录）。"""
    base = _session_image_base(session, request, workbook, project_id)
    local_dir, layout = _case_image_dir(base, case_id, source_sheet)
    if layout == "none" and _session_project_id(session, project_id):
        legacy_base = _session_image_base(session, request, workbook, use_project=False)
        legacy_dir, legacy_layout = _case_image_dir(legacy_base, case_id, source_sheet)
        if legacy_layout != "none":
            return legacy_dir, legacy_layout
    return local_dir, layout


@router.get("/cases/images")
async def list_case_images(
    request: Request,
    case_id: str = Query("", description="用例 ID"),
    sheet: Annotated[str, Query(description="用例所在 Sheet（同一 case_id 可能出现在多个 Sheet）")] = "",
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """列出该用例在后端服务器上生成的 PNG 图片（供前端查看 YUV 出图）。"""
    session = request.state.session
    case_id = (case_id or "").strip()
    if not case_id:
        raise HTTPException(status_code=400, detail="请提供 case_id")

    local_dir, layout = _resolve_case_image_dir(
        session, request, case_id, sheet, workbook, project_id)
    if not local_dir:
        return {
            "case_id": case_id,
            "images": [],
            "message": "未找到该用例的图片目录",
        }
    if layout == "legacy" and not _legacy_images_match_sheet(session, case_id, sheet):
        return {
            "case_id": case_id,
            "images": [],
            "message": "该 Sheet 未生成图片（同名 case_id 的图片属于其他 Sheet）",
        }
    if not os.path.isdir(local_dir):
        return {
            "case_id": case_id,
            "images": [],
            "message": "未找到该用例的图片目录（可能尚未执行或已被清理）",
        }

    images = []
    entries = sorted(os.listdir(local_dir))
    # 同名 .yuv 视为该 PNG 的源文件（大小写不敏感），便于前端标注来源
    yuv_by_stem = {
        os.path.splitext(name)[0].lower(): name
        for name in entries
        if name.lower().endswith(".yuv") and os.path.isfile(os.path.join(local_dir, name))
    }
    for name in entries:
        path = os.path.join(local_dir, name)
        if name.lower().endswith(".png") and os.path.isfile(path):
            source_name = yuv_by_stem.get(os.path.splitext(name)[0].lower(), "")
            images.append({
                "name": name,
                "size": os.path.getsize(path),
                "source_name": source_name,
            })

    return {
        "case_id": case_id,
        "dir": local_dir,
        "images": images,
        "message": "" if images else "该用例目录下未找到 PNG 图片",
    }


@router.post("/cases/images/availability")
async def case_images_availability(
    request: Request,
    cases: List[CaseImageRef],
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """批量查询这些用例在后端是否已生成 PNG 图片（只查目录，不读取图片内容）。

    前端据此决定是否展示「查看 YUV 出图」入口：只要用例目录下存在 PNG 即可，
    与用例 PASS/FAIL 状态无关。返回键为 ``case_key``（同一 case_id 在
    多个 Sheet 重复时不会互相覆盖）。
    """
    session = request.state.session
    available: dict = {}
    for item in cases or []:
        case_id = (item.case_id or "").strip()
        key = (item.case_key or "").strip() or f"{item.source_sheet}:{case_id}"
        if not case_id:
            continue
        try:
            local_dir, layout = _resolve_case_image_dir(
                session, request, case_id, item.source_sheet or "", workbook, project_id)
        except HTTPException:
            available[key] = False
            continue
        if (layout == "legacy"
                and not _legacy_images_match_sheet(
                    session, case_id, item.source_sheet or "")):
            available[key] = False
            continue
        if not local_dir or not os.path.isdir(local_dir):
            available[key] = False
            continue
        try:
            available[key] = any(
                name.lower().endswith(".png") and os.path.isfile(os.path.join(local_dir, name))
                for name in os.listdir(local_dir)
            )
        except OSError:
            available[key] = False
    return {"cases": available}


_IMAGE_ARCHIVE_EXTS = (".png", ".yuv", ".raw")


def _collect_archive_files(root: str) -> list[tuple[str, str]]:
    """递归收集 root 下所有 png / yuv / raw 文件，返回 ``[(绝对路径, zip 内相对路径)]``。"""
    collected: list[tuple[str, str]] = []
    root_abs = os.path.abspath(root)
    for dirpath, _dirnames, filenames in os.walk(root_abs):
        for name in sorted(filenames):
            if not name.lower().endswith(_IMAGE_ARCHIVE_EXTS):
                continue
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root_abs).replace(os.sep, "/")
            collected.append((full, rel))
    return collected


@router.get("/cases/images/download-all")
async def download_all_case_images(
    request: Request,
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    scope: Annotated[str, Query(description="范围：留空=当前测试用例；client=当前前端 IP 下全部文件")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """一键下载：把当前前端在后端保存的所有 png / yuv / raw 图片打包为 zip。

    默认按「前端 IP + 当前测试用例名称（``workbook``，缺省取当前会话上传的
    Excel 文件名）」查找目录；传 ``scope=client`` 时打包该前端 IP 下全部文件。
    zip 内保留相对目录结构（``<Sheet>/<case_id>/<文件名>``）。
    """
    import io
    import zipfile
    from urllib.parse import quote

    session = request.state.session
    scope = (scope or "").strip().lower()
    pid = _session_project_id(session, project_id)
    if scope == "client":
        from app.core.image_store import client_ip_dir_name, image_storage_root, resolve_client_ip
        ip = resolve_client_ip(request) or str(getattr(session, "client_ip", "") or "")
        candidates = []
        if pid:
            candidates.append(os.path.join(image_storage_root(pid), client_ip_dir_name(ip)))
        candidates.append(os.path.join(image_storage_root(), client_ip_dir_name(ip)))
        base_dir = candidates[0]
        for candidate in candidates[1:]:
            if not (os.path.isdir(base_dir) and _collect_archive_files(base_dir)) \
                    and os.path.isdir(candidate) and _collect_archive_files(candidate):
                base_dir = candidate
        zip_stem = f"{client_ip_dir_name(ip)}_all_images"
    else:
        base_dir = _session_image_base(session, request, workbook, project_id)
        if pid and not (os.path.isdir(base_dir) and _collect_archive_files(base_dir)):
            legacy_base = _session_image_base(session, request, workbook, use_project=False)
            if os.path.isdir(legacy_base) and _collect_archive_files(legacy_base):
                base_dir = legacy_base
        zip_stem = f"{image_zip_prefix(workbook, session)}_all_images"

    base_abs = os.path.abspath(base_dir)
    files = _collect_archive_files(base_abs) if os.path.isdir(base_abs) else []
    if not files:
        raise HTTPException(status_code=404, detail="后端没有可下载的 png / yuv / raw 图片（可能尚未执行或已被清理）")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for full, rel in files:
            zf.write(full, arcname=rel)
    zip_name = f"{zip_stem}.zip"
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(zip_name)}",
        "Cache-Control": "no-store",
    }
    return Response(content=buf.getvalue(), media_type="application/zip", headers=headers)


def image_zip_prefix(workbook: str, session) -> str:
    """zip 文件名前缀：取测试用例文件名（去扩展名），缺失时退回项目 ID / 未命名。"""
    name = _session_workbook_name(session, workbook)
    base = os.path.splitext(os.path.basename(name))[0] or name
    return base or "case"


@router.get("/cases/images/{case_id}/download")
async def download_case_images(
    request: Request,
    case_id: str,
    sheet: Annotated[str, Query(description="用例所在 Sheet（同一 case_id 可能出现在多个 Sheet）")] = "",
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """把某条用例在后端生成的 PNG 图片打包为 zip 下载（供前端保存到本机）。"""
    import io
    import zipfile
    from urllib.parse import quote

    session = request.state.session
    case_id = (case_id or "").strip()
    if not case_id:
        raise HTTPException(status_code=400, detail="请提供 case_id")

    local_dir, layout = _resolve_case_image_dir(
        session, request, case_id, sheet, workbook, project_id)
    if layout == "legacy" and not _legacy_images_match_sheet(session, case_id, sheet):
        raise HTTPException(
            status_code=404,
            detail="该 Sheet 未生成图片（同名 case_id 的图片属于其他 Sheet）",
        )
    if not local_dir or not os.path.isdir(local_dir):
        raise HTTPException(status_code=404, detail="未找到该用例的图片（可能尚未执行或已被清理）")
    names = sorted(
        name for name in os.listdir(local_dir)
        if name.lower().endswith(".png") and os.path.isfile(os.path.join(local_dir, name))
    )
    if not names:
        raise HTTPException(status_code=404, detail="该用例下没有可下载的 PNG 图片")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in names:
            zf.write(os.path.join(local_dir, name), arcname=name)
    zip_name = f"{case_id}_images.zip"
    headers = {
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(zip_name)}",
        "Cache-Control": "no-store",
    }
    return Response(content=buf.getvalue(), media_type="application/zip", headers=headers)


@router.get("/cases/images/{case_id}/{filename}")
async def get_case_image(
    request: Request,
    case_id: str,
    filename: str,
    sheet: Annotated[str, Query(description="用例所在 Sheet（同一 case_id 可能出现在多个 Sheet）")] = "",
    workbook: Annotated[str, Query(description="测试用例文件名（上传的 Excel 名，空则取当前会话）")] = "",
    project_id: Annotated[str, Query(description="项目 ID（空则取当前会话绑定项目）")] = "",
):
    """读取单张保存在后端服务器上的用例图片（仅允许 PNG）。

    同名 PNG 会被下一轮执行覆盖，因此统一下发 ``Cache-Control: no-store``：
    浏览器不保留任何副本，每次打开弹窗都直接读取磁盘上的最新文件，
    绝不出现“执行完了还看到上一轮图”的情况。代价是每次重新传输整张 PNG，
    出图通常是几十 KB ~ 几 MB，可接受。

    改成 ``no-cache``（允许本地留副本、靠 ETag 条件请求校验）需要服务端
    自己处理 If-None-Match 并返回 304，因为 Starlette 0.37 的 FileResponse
    不解析条件请求，只加头的话每次仍会传全量 body。
    """
    session = request.state.session
    if not filename.lower().endswith(".png"):
        raise HTTPException(status_code=400, detail="仅支持查看 PNG 图片")

    local_dir, layout = _resolve_case_image_dir(
        session, request, case_id, sheet, workbook, project_id)
    if not local_dir:
        raise HTTPException(status_code=404, detail="未找到该用例的图片目录")
    if layout == "legacy" and not _legacy_images_match_sheet(session, case_id, sheet):
        raise HTTPException(
            status_code=404,
            detail="该 Sheet 未生成图片（同名 case_id 的图片属于其他 Sheet）",
        )
    local_dir_abs = os.path.abspath(local_dir)
    resolved = os.path.abspath(os.path.join(local_dir_abs, filename))
    if not resolved.startswith(local_dir_abs + os.sep):
        raise HTTPException(status_code=400, detail="非法图片路径")

    # 先 stat 一次：既校验存在性，也交给 FileResponse 复用，避免重复 stat
    try:
        stat_result = os.stat(resolved)
    except OSError:
        raise HTTPException(status_code=404, detail="图片不存在（可能已被清理）")

    return FileResponse(
        resolved,
        media_type="image/png",
        filename=filename,
        stat_result=stat_result,
        headers={"Cache-Control": "no-store"},
    )


def _legacy_images_match_sheet(session, case_id: str, source_sheet: str) -> bool:
    """旧布局目录没有 Sheet 维度：用会话执行状态判断图片是否属于该 Sheet。

    同一 case_id 在多个 Sheet 重复时，没执行过该用例的 Sheet 不该显示
    其他 Sheet 执行产生的图片。返回 False 表示“图片属于别的 Sheet”。
    """
    cases = [
        c for c in (getattr(session, "test_cases", []) or [])
        if isinstance(c, dict) and str(c.get("case_id") or "").strip() == case_id
    ]
    if len(cases) <= 1:
        return True
    target = next(
        (c for c in cases
         if str(c.get("source_sheet") or "") == str(source_sheet or "")),
        None,
    )
    if target is None:
        return True
    if str(target.get("status") or "").strip().upper() not in ("", "NT"):
        return True
    others_executed = any(
        str(c.get("source_sheet") or "") != str(source_sheet or "")
        and str(c.get("status") or "").strip().upper() not in ("", "NT")
        for c in cases
    )
    return not others_executed


@router.post("/cases/select")
async def select_cases(request: Request, case_keys: List[str], selected: bool = True):
    """按用例唯一键（``case_key``）批量选择/取消选择用例。

    ``case_key`` 形如 ``Sheet:行号:用例ID``。不能按 ``case_id`` 匹配：
    不同 Sheet 可能存在相同的用例 ID，按 ID 选择会误伤其它页签的同名
    用例（例如只勾选 2 条，实际被选中 4 条）。
    """
    session = request.state.session
    targets = set(case_keys)
    if not targets:
        return {"message": "更新成功"}
    for c in session.test_cases:
        key = c.get("case_key") or (
            f"{c.get('source_sheet', '')}:{c.get('row_number', 0)}:"
            f"{c.get('case_id', '')}"
        )
        if key in targets:
            c["selected"] = selected
    return {"message": "更新成功"}


def _write_case_log_files(log_path: str, log_text: str) -> None:
    """把编辑后的执行日志写回聚合日志与按终端落盘的日志文件。

    日志文本仍带 ``===== 终端 =====`` 分段时按终端重写，板端日志页可继续分栏展示；
    没有分段时删除旧的终端文件，退化为聚合日志。
    """
    import glob
    import re
    from app.core.terminal_log import (
        MANIFEST_SUFFIX, TERMINAL_LOG_SUFFIX, parse_terminal_log,
    )

    if not (log_path or "").strip():
        return
    resolved = _safe_log_path(log_path)
    os.makedirs(os.path.dirname(resolved) or ".", exist_ok=True)
    with open(resolved, "w", encoding="utf-8") as f:
        f.write(log_text)

    base = os.path.splitext(resolved)[0]
    manifest_path = f"{base}{MANIFEST_SUFFIX}"

    # 先删除旧终端日志与清单，避免编辑后仍显示旧内容
    old_files: List[str] = []
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        if isinstance(manifest, dict):
            old_files = [
                str(item.get("file") or "")
                for item in manifest.get("terminals", []) or []
                if isinstance(item, dict)
            ]
    except (OSError, ValueError):
        pass
    old_files.extend(glob.glob(f"{base}.*{TERMINAL_LOG_SUFFIX}"))
    for file_path in old_files:
        if not file_path:
            continue
        try:
            os.remove(_safe_log_path(file_path))
        except (OSError, HTTPException):
            continue
    try:
        os.remove(manifest_path)
    except OSError:
        pass

    # 按编辑后的文本重新拆分终端日志
    entries = []
    for label, content in parse_terminal_log(log_text):
        if not content.strip():
            continue
        safe_label = re.sub(
            r"[^0-9A-Za-z_.()\-一-鿿]+", "_", label or "terminal"
        ).strip("_") or "terminal"
        path = f"{base}.{safe_label}{TERMINAL_LOG_SUFFIX}"
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"===== {label} =====\n{content}")
        entries.append({"label": label, "file": path})
    if entries:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump({"terminals": entries}, f, ensure_ascii=False, indent=2)


@router.post("/cases/update")
async def update_case(request: Request, payload: CaseUpdateRequest):
    """更新单条用例的测试步骤 / 预期结果 / 实际结果 / 执行日志 / 手动高亮行。"""
    session = request.state.session
    if session.is_running:
        raise HTTPException(status_code=400, detail="执行进行中，暂不能编辑用例内容")

    if (
        payload.new_case_id is None
        and payload.description is None
        and payload.status is None
        and payload.test_steps is None
        and payload.expected_result is None
        and payload.result_text is None
        and payload.log_text is None
        and payload.manual_evidence is None
        and payload.manual_evidence_lines is None
        and payload.manual_evidence_mode is None
    ):
        raise HTTPException(status_code=400, detail="缺少要更新的字段")

    key = (payload.case_key or "").strip()
    cid = (payload.case_id or "").strip()
    if not key and not cid:
        raise HTTPException(status_code=400, detail="缺少 case_key 或 case_id")

    matched_case = None
    matched_key = ""
    for c in session.test_cases:
        case_key = c.get("case_key") or (
            f"{c.get('source_sheet', '')}:{c.get('row_number', 0)}:{c.get('case_id', '')}"
        )
        matched = (
            (key and case_key == key)
            or (not key and cid and c.get("case_id") == cid)
        )
        if matched:
            matched_case = c
            matched_key = case_key
            break

    if not matched_case:
        raise HTTPException(status_code=404, detail="未找到对应用例")

    updated_fields = []
    if payload.new_case_id is not None:
        new_case_id = str(payload.new_case_id).strip()
        if not new_case_id:
            raise HTTPException(status_code=400, detail="用例编号不能为空")
        if len(new_case_id) > 255:
            raise HTTPException(status_code=400, detail="用例编号过长（最多 255 个字符）")
        if matched_case.get("case_id") != new_case_id:
            matched_case["case_id"] = new_case_id
            updated_fields.append("用例编号")
    if payload.description is not None:
        if matched_case.get("description") != payload.description:
            matched_case["description"] = payload.description
            updated_fields.append("用例描述")
    if payload.status is not None:
        # 手动修改测试状态：只改状态列，不覆盖实际结果 / BUG 判定内容。
        # 下载结果时 ``_apply_edits_to_handler`` 会把这个状态写回工作簿。
        status = normalize_case_status(payload.status)
        if not status:
            allowed = "、".join(["Pass", "Fail", "NT", "NA", "BLOCK", "Review"])
            raise HTTPException(
                status_code=400,
                detail=f"无效的测试状态，可选值：{allowed}",
            )
        if matched_case.get("status") != status:
            matched_case["status"] = status
            updated_fields.append("测试状态")
    if payload.test_steps is not None:
        matched_case["test_steps"] = payload.test_steps
        updated_fields.append("测试步骤")
        # 步骤已变化，清除旧的解析缓存，避免执行时仍发送旧命令
        parsed_steps = getattr(session, "ai_parsed_steps", None)
        if isinstance(parsed_steps, dict):
            parsed_steps.pop(matched_key, None)
    if payload.expected_result is not None:
        matched_case["expected_result"] = payload.expected_result
        # 预期结果变化后重新提取关键字，保证执行判定使用最新内容
        from app.core.excel_handler import ExcelHandler
        matched_case["expected_keywords"] = ExcelHandler._parse_expected_keywords(
            payload.expected_result
        )
        updated_fields.append("预期结果")
    if payload.result_text is not None:
        # 前端「实际结果」单元格展示的是 BUG 列文本，编辑后直接写回该字段
        from app.core.remarks import extract_evidence_lines
        old_judgment = str(matched_case.get("judgment") or "")
        new_evidence = extract_evidence_lines(payload.result_text)
        # 实际结果中的 ``- 证据`` 行就是日志高亮依据。编辑后同步刷新
        # ai_evidence，否则日志弹窗与下载的日志图片仍按旧证据高亮。
        # 原来 BUG 列不含证据行时，保留 AI 判定阶段记录的证据，避免仅改
        # 判定理由就把高亮清空。
        if new_evidence or extract_evidence_lines(old_judgment):
            matched_case["ai_evidence"] = new_evidence
        matched_case["judgment"] = payload.result_text
        updated_fields.append("实际结果")
    if payload.log_text is not None:
        log_text = (payload.log_text or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        # 与草稿恢复保持一致的长度上限，避免异常数据占满内存
        if len(log_text) > 2_000_000:
            log_text = log_text[:2_000_000] + "\n... (日志过长已截断)"
        _write_case_log_files((matched_case.get("log_file") or "").strip(), log_text)

        from app.core.remarks import strip_log_section
        marker = "--- 执行日志 ---"
        existing = str(matched_case.get("remarks") or "")
        if marker in existing:
            base = strip_log_section(existing).strip()
        elif existing.lstrip().startswith("[AI判定]"):
            # 旧记录的备注只有 AI 判定段，没有日志分隔符
            base = existing.strip()
        else:
            # 纯日志备注：整段都是旧日志，不能当作日志前的内容保留
            base = ""
        if log_text.strip():
            matched_case["remarks"] = (
                (base + "\n" if base else "") + marker + "\n" + log_text
            )
        else:
            matched_case["remarks"] = base
        # 日志内容已变化，按行号选择的高亮行已失效，清空以免高亮错行
        matched_case["manual_evidence"] = []
        matched_case["manual_evidence_lines"] = []
        matched_case["manual_evidence_mode"] = "line"
        updated_fields.append("执行日志")

    manual_updated = False
    if payload.manual_evidence is not None:
        # 手动高亮的内容快照按与日志图片一致的规则归一化空白，去重后保存；
        # 为空表示恢复使用 AI 证据。
        manual: List[str] = []
        for line in payload.manual_evidence[:1000]:
            normalized = " ".join(str(line or "").split())
            if normalized and normalized not in manual:
                manual.append(normalized)
        matched_case["manual_evidence"] = manual
        manual_updated = True
    if payload.manual_evidence_lines is not None:
        # 按行号选择时保存 ``[终端标签, 行号]`` 的 JSON 标识，避免内容重复行互相干扰
        line_ids: List[str] = []
        for line_id in payload.manual_evidence_lines[:2000]:
            value = str(line_id or "").strip()
            if value and value not in line_ids:
                line_ids.append(value)
        matched_case["manual_evidence_lines"] = line_ids
        manual_updated = True
    if payload.manual_evidence_mode is not None:
        mode = str(payload.manual_evidence_mode or "").strip().lower()
        matched_case["manual_evidence_mode"] = (
            mode if mode in ("line", "content") else "line"
        )
        manual_updated = True
    if manual_updated:
        updated_fields.append("手动高亮行")

    return {
        "message": f"{'、'.join(updated_fields)}已更新",
        "case_key": matched_key,
        "case": matched_case,
    }


@router.post("/cases/export")
async def export_test_cases(
    request: Request,
    payload: Optional[TestCaseExportRequest] = None,
):
    """下载一份不含任何执行信息的测试用例 Excel。

    直接以当前用例定义（前端提交的字段优先，其次为会话内容）生成下载副本：
    测试类型 / 需求 ID / 设计方法 / 描述 / 前置条件 / 测试步骤 / 预期结果 /
    优先级保留，实际结果、状态、BUG 判定、备注日志、测试版本、测试人员与
    测试日期全部清空，备注单元格上的日志/截图也一并移除。

    不检查用例内容是否有改动，也不会覆盖服务器上的上传文件。
    """
    session = request.state.session
    if not session.test_cases:
        raise HTTPException(status_code=400, detail="请先上传测试用例文件")

    # 请求可携带界面当前展示的定义字段：生成下载副本前同步到会话，
    # 保证下载内容与用户看到的一致
    if payload and payload.cases:
        _sync_session_case_content(session, payload.cases)

    path = _resolve_result_excel(session)
    if not path:
        raise HTTPException(
            status_code=404, detail="未找到上传的测试用例 Excel 文件"
        )

    from app.core.excel_handler import ExcelHandler

    filename = os.path.basename(path)
    stem = os.path.splitext(filename)[0]
    download_name = f"{stem}_测试用例.xlsx"

    tmp_dir = tempfile.mkdtemp(prefix="cases_export_")
    tmp_path = os.path.join(tmp_dir, download_name)
    handler = ExcelHandler()
    try:
        handler.load(path)
        # 写入当前用例定义；即使内容与文件一致也继续生成下载副本
        handler.write_case_content(
            _get_cases_as_objects(session), output_path=tmp_path
        )
        # 清空所有执行信息，只保留用例定义
        handler.clear_execution_info()
        handler.workbook.save(tmp_path)
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"导出测试用例失败: {exc}")
    finally:
        try:
            handler.close()
        except Exception:
            pass

    return FileResponse(
        tmp_path,
        filename=download_name,
        media_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
        background=BackgroundTask(shutil.rmtree, tmp_dir, True),
    )


@router.post("/cases/restore-logs")
async def restore_case_logs(request: Request, payload: RestoreCaseLogsRequest):
    """把日志草稿中的执行日志文本恢复到当前会话用例。

    下载结果时备注列可能只剩日志图片，文本由前端草稿箱保存。重新上传用例文件后
    调用本接口把日志写回会话用例，之后下载结果（文字模式）仍可保留日志文本，
    下载图片模式也会用恢复的日志重新渲染。
    """
    session = request.state.session
    if session.is_running:
        raise HTTPException(status_code=400, detail="执行进行中，暂不能恢复执行日志")
    if not session.test_cases:
        raise HTTPException(status_code=400, detail="请先上传测试用例文件")
    if not payload.cases:
        raise HTTPException(status_code=400, detail="草稿中没有可恢复的日志")

    from app.core.remarks import strip_log_section
    from app.core.terminal_log import format_terminal_log

    marker = "--- 执行日志 ---"
    applied = 0
    missing: List[str] = []

    for item in payload.cases:
        key = (item.case_key or "").strip()
        cid = (item.case_id or "").strip()
        # 统一按「板端日志系统」的终端分段格式存储备注日志：
        # 草稿提供 terminals 时重新拼成 ``===== 终端 =====`` 分段，
        # 旧草稿只有 log_text 时原样兼容。
        terminal_text = format_terminal_log(
            [(t.label, t.content) for t in item.terminals]
        )
        log_text = terminal_text or (
            (item.log_text or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        )
        # 限制单条日志长度，避免异常数据占满内存
        if len(log_text) > 2_000_000:
            log_text = log_text[:2_000_000] + "\n... (日志过长已截断)"
        if not log_text and not (item.remarks or "").strip():
            continue

        def _session_case_key(case) -> str:
            return case.get("case_key") or (
                f"{case.get('source_sheet', '')}:"
                f"{case.get('row_number', 0)}:{case.get('case_id', '')}"
            )

        matched_case = None
        if key:
            for c in session.test_cases:
                if _session_case_key(c) == key:
                    matched_case = c
                    break
        if matched_case is None and cid:
            # case_key 不匹配（例如重新上传后行号变化）或旧版导出文本没有
            # case_key 时，按 case_id 回退；重复 ID 再用用例描述 / 表名区分，
            # 仍无法唯一确定时宁可不恢复，也不写到错误的行
            candidates = [c for c in session.test_cases if c.get("case_id") == cid]
            if len(candidates) == 1:
                matched_case = candidates[0]
            elif candidates:
                if key:
                    sheet = key.rsplit(":", 2)[0]
                    by_sheet = [
                        c for c in candidates
                        if (c.get("source_sheet") or "") == sheet
                    ]
                    if len(by_sheet) == 1:
                        matched_case = by_sheet[0]
                if matched_case is None:
                    description = (item.description or "").strip()
                    if description:
                        by_description = [
                            c for c in candidates
                            if str(c.get("description") or "").strip() == description
                        ]
                        if len(by_description) == 1:
                            matched_case = by_description[0]
                if matched_case is None:
                    status = (item.status or "").strip().upper()
                    if status:
                        by_status = [
                            c for c in candidates
                            if str(c.get("status") or "").strip().upper() == status
                        ]
                        if len(by_status) == 1:
                            matched_case = by_status[0]

        if matched_case is None:
            missing.append(key or cid)
            continue

        existing = str(matched_case.get("remarks") or "")
        base = strip_log_section(existing).strip() if marker in existing else existing.strip()
        if log_text:
            matched_case["remarks"] = (
                (base + "\n" if base else "") + marker + "\n" + log_text
            )
        elif item.remarks.strip():
            matched_case["remarks"] = item.remarks.strip()

        if (item.status or "").strip():
            matched_case["status"] = item.status.strip()
        if item.duration_seconds is not None:
            matched_case["duration_seconds"] = max(
                float(item.duration_seconds or 0.0), 0.0
            )
        if item.actual_result:
            matched_case["actual_result"] = item.actual_result
        if item.judgment:
            matched_case["judgment"] = item.judgment
        if item.ai_evidence:
            matched_case["ai_evidence"] = list(item.ai_evidence)
        if item.manual_evidence is not None:
            matched_case["manual_evidence"] = list(item.manual_evidence)
        if item.manual_evidence_lines is not None:
            matched_case["manual_evidence_lines"] = list(item.manual_evidence_lines)
        if item.manual_evidence_mode:
            matched_case["manual_evidence_mode"] = (
                item.manual_evidence_mode
                if item.manual_evidence_mode in ("line", "content")
                else "content"
            )
        applied += 1

    if applied:
        print(f"[INFO] 日志草稿已恢复 {applied} 条用例执行日志")

    return {
        "message": f"已恢复 {applied} 条用例执行日志",
        "applied": applied,
        "missing": missing,
    }


@router.post("/ssh/config")
async def set_ssh_config(request: Request, config: SSHConfig):
    """设置 SSH 配置"""
    session = request.state.session
    session.ssh_config = config
    session.ssh_status = SSHStatus(
        connected=False,
        tested=False,
        mode=config.login_mode,
        message="SSH 配置已更新，请重新测试连接",
    )
    session.config_store.save("ssh_config", config)
    return {"message": "SSH 配置已保存"}


@router.get("/ssh/config")
async def get_ssh_config(request: Request):
    """获取 SSH 配置"""
    session = request.state.session
    return session.ssh_config


@router.get("/ssh/status")
async def get_ssh_status(request: Request):
    """获取 SSH 连接状态"""
    session = request.state.session
    return session.ssh_status


@router.post("/ssh/test")
async def test_ssh_connection(request: Request, config: Optional[SSHConfig] = None):
    """测试 SSH 连接"""
    session = request.state.session
    target_config = config or session.ssh_config

    if not target_config.host:
        raise HTTPException(status_code=400, detail="请先填写目标板端 SSH 主机")

    if target_config.login_mode == "jump":
        if not target_config.jump_host:
            raise HTTPException(status_code=400, detail="已选择跳板机模式，请填写跳板机主机")
        if not target_config.jump_username:
            raise HTTPException(status_code=400, detail="已选择跳板机模式，请填写跳板机用户名")

    ssh = SSHManager(target_config)
    success, message = ssh.test_connection()
    status = SSHStatus(
        connected=success,
        tested=True,
        mode=target_config.login_mode,
        message=message,
    )
    session.ssh_status = status

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # 连接测试通过后，该配置即为实际执行使用的配置：更新会话并持久化
    session.ssh_config = target_config
    session.config_store.save("ssh_config", target_config)
    return status


@router.post("/workspace/config")
async def set_workspace(request: Request, config: WorkspaceConfig):
    """设置工作区配置"""
    session = request.state.session
    session.workspace = config
    session.config_store.save("workspace", config)
    return {"message": "工作区配置已保存"}


@router.get("/execute/current")
async def get_current_execution(request: Request):
    """获取当前执行任务摘要"""
    session = request.state.session
    return session.current_task


@router.get("/workspace/config")
async def get_workspace(request: Request):
    """获取工作区配置"""
    session = request.state.session
    return session.workspace


def _reset_selected_case_results(cases: List[dict]) -> None:
    """清空选中用例上一轮的执行结果，避免旧结论残留到本轮执行。

    日志草稿恢复会把状态、实际结果与「BUG」列 AI 判定写回会话用例；如果这里只清
    状态 / 备注而不清 ``judgment``，``build_judgment_from_case`` 会回退到该字段，
    本轮没有 AI 判定时实际结果仍显示上一次的 ``[AI判定] Pass (置信度=…)``。
    """
    for c in cases:
        if not c.get("selected", False):
            continue
        c["status"] = "NT"
        c["actual_result"] = ""
        c["duration_seconds"] = 0.0
        c["log_file"] = ""
        c["remarks"] = ""
        c["judgment"] = ""
        c["ai_judged"] = False
        c["ai_status"] = ""
        c["ai_confidence"] = 0.0
        c["ai_reason"] = ""
        c["ai_evidence"] = []
        # 新执行会产生新日志，旧的日志高亮行不再适用
        c["manual_evidence"] = []
        c["manual_evidence_lines"] = []
        c["manual_evidence_mode"] = "line"
        c["bug_description"] = ""
        c["bug_severity"] = ""


def _ensure_session_cases_from_project(session, project_id_hint: str = "") -> None:
    """后端重启/会话内存丢失后，按项目与版本从磁盘恢复用例，避免“请先上传用例文件”。"""
    if session.test_cases:
        return
    project_id = project_id_hint or getattr(session, "project_id", "") or ""
    if not project_id:
        return
    try:
        from app.core import creator_store
        cases = creator_store.load_test_cases(
            project_id, getattr(session, "case_version", "") or "")
    except Exception:
        return
    if cases:
        session.test_cases = cases
        session.project_id = project_id


@router.post("/execute/start")
async def start_execution(request: Request, payload: Optional[ExecuteRequest] = None):
    """启动测试执行（通过 WebSocket 推送结果）"""
    session = request.state.session

    if session.is_running:
        # 兼容历史异常遗留的“僵尸运行态”：后台任务已是终态（finished/failed/stopped）
        # 但 is_running 未复位时，自动清理后允许启动下一次执行。
        task_status = (session.current_task.status or "") if session.current_task else ""
        if task_status in ("finished", "failed", "stopped"):
            session.is_running = False
            session.executor = None
        else:
            raise HTTPException(status_code=400, detail="执行已在进行中")

    # 绑定测试项目：请求显式给出时以请求为准，否则沿用会话已绑定的项目
    if payload and payload.project_id:
        session.project_id = payload.project_id

    _ensure_session_cases_from_project(session, payload.project_id if payload else "")

    if not session.test_cases:
        raise HTTPException(status_code=400, detail="请先上传用例文件")

    cases = session.test_cases
    if payload and payload.case_ids:
        # case_ids 字段实际传的是 case_key（唯一标识），兼容旧的 case_id 传法
        selected_keys = set(payload.case_ids)
        for c in cases:
            c_key = c.get("case_key", "")
            c_id = c.get("case_id", "")
            c["selected"] = c_key in selected_keys or c_id in selected_keys

    selected_cases = [c for c in cases if c.get("selected", False)]
    if not selected_cases:
        raise HTTPException(status_code=400, detail="请至少选择一条要执行的测试用例")

    ssh_config = session.ssh_config
    if not ssh_config or not ssh_config.host:
        raise HTTPException(status_code=400, detail="请先配置 SSH 连接")

    if ssh_config.login_mode == "jump" and not ssh_config.jump_host:
        raise HTTPException(status_code=400, detail="当前为跳板机模式，请先配置跳板机信息")

    # 执行测试时不调用步骤解析：取消上传后尚未完成的异步解析任务
    ai_parse_task = getattr(session, "ai_parse_task", None)
    if ai_parse_task and not ai_parse_task.done():
        ai_parse_task.cancel()
    session.ai_parse_task = None

    # 参数校验通过后再清空选中用例的旧结果：启动失败（例如 SSH 未配置）时
    # 仍保留草稿恢复出来的执行记录，方便用户修正配置后再次执行。
    _reset_selected_case_results(cases)

    current_task = ExecutionTask.new_task(len(selected_cases))
    session.current_task = current_task

    # 在后台启动执行；保存任务句柄，停止按钮可直接 cancel 强制中断
    import asyncio
    session.execution_task = asyncio.create_task(_run_execution(session))
    return {
        "message": "执行已启动",
        "selected_count": len(selected_cases),
        "task_id": current_task.task_id,
    }


def _sync_cases_to_state(session, cases, executed_case_keys: Optional[set] = None):
    """将执行后的 TestCase 对象同步回 session.test_cases。

    按 case_key 匹配更新 status 和 actual_result，确保下次启动或 GET /cases 时
    能看到最新执行结果。``executed_case_keys`` 非空时只同步本次实际执行过的
    用例：未执行用例保持会话原内容，避免把上一轮遗留的日志 / 状态写入
    未选中的行。
    """
    from app.core.remarks import build_judgment_from_case, build_remark_from_case

    state_cases = session.test_cases
    # 构建 case_key → 已执行 case 的映射
    executed_map = {}
    for c in cases:
        key = c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}"
        executed_map[key] = c

    for sc in state_cases:
        key = sc.get("case_key", "")
        if executed_case_keys is not None and key not in executed_case_keys:
            continue
        if key in executed_map:
            ec = executed_map[key]
            sc["status"] = ec.status or sc.get("status", "NT")
            sc["duration_seconds"] = float(getattr(ec, "duration_seconds", 0.0) or 0.0)
            if ec.actual_result:
                sc["actual_result"] = ec.actual_result
            if ec.log_file:
                sc["log_file"] = ec.log_file
            if ec.tester:
                sc["tester"] = ec.tester
            if ec.test_version:
                sc["test_version"] = ec.test_version
            if ec.test_date:
                sc["test_date"] = ec.test_date
            # 同步 AI 判定详情与备注内容，供 GET /cases 重新加载时直接带回
            sc["ai_judged"] = bool(getattr(ec, "ai_judged", False))
            sc["ai_status"] = getattr(ec, "ai_status", "") or ""
            sc["ai_confidence"] = getattr(ec, "ai_confidence", 0.0) or 0.0
            sc["ai_reason"] = getattr(ec, "ai_reason", "") or ""
            sc["ai_evidence"] = getattr(ec, "ai_evidence", []) or []
            sc["manual_evidence"] = getattr(ec, "manual_evidence", []) or []
            sc["manual_evidence_lines"] = getattr(ec, "manual_evidence_lines", []) or []
            sc["manual_evidence_mode"] = getattr(ec, "manual_evidence_mode", "line") or "line"
            sc["bug_description"] = getattr(ec, "bug_description", "") or ""
            sc["bug_severity"] = getattr(ec, "bug_severity", "") or ""
            sc["judgment"] = build_judgment_from_case(ec)
            sc["remarks"] = build_remark_from_case(ec)


async def _generate_ai_bug_descriptions(
    ai_service,
    cases: List[TestCase],
    timeout: float = 45,
    concurrency: int = 4,
) -> int:
    """为失败用例生成 BugList 描述与 Severity，返回成功生成的数量。

    单条失败不影响其它用例；AI 不可用或超时时由调用方回退到判定理由/默认等级。
    """
    if not ai_service or not getattr(ai_service, "enabled", False):
        return 0

    targets = [
        c for c in cases if (c.status or "").strip().lower() == "fail"
    ]
    if not targets:
        return 0

    semaphore = asyncio.Semaphore(max(1, concurrency))
    generated = 0

    async def _one(case: TestCase):
        nonlocal generated
        async with semaphore:
            try:
                result = await asyncio.wait_for(
                    ai_service.generate_bug_description(
                        case_id=case.case_id,
                        case_description=case.description,
                        expected_result=case.expected_result,
                        actual_result=case.actual_result,
                        test_steps=case.test_steps,
                        ai_reason=getattr(case, "ai_reason", "") or "",
                        evidence=getattr(case, "ai_evidence", None) or [],
                    ),
                    timeout=timeout,
                )
                if result and (result.get("description") or result.get("severity")):
                    if result.get("description"):
                        case.bug_description = result["description"]
                    if result.get("severity"):
                        case.bug_severity = result["severity"]
                    generated += 1
            except Exception:
                # 单条生成失败时使用原有的判定理由作为描述
                pass

    await asyncio.gather(*(_one(case) for case in targets))
    return generated


async def _run_execution(session):
    """后台执行测试（per-session 隔离）。

    停止语义：用户点停止只置标志，最终结束态（finished/stopped/failed）在此处统一判定与广播，
    避免中途多次广播 execution_stopped 与状态错乱。
    """
    session.is_running = True
    session._stop_requested = False
    current_task = session.current_task
    manager = session.ws_manager

    # 执行日志（非板端日志）：从任务开始起记录所有 send_log 消息，
    # 执行结束后可在「执行日志」页回看，不再依赖浏览器实时缓冲区。
    try:
        # 日志目录与图片下载目录同一套逻辑：项目目录（或全局根目录）/ 前端 IP / 测试用例名称
        log_base = _session_log_base(session)
        manager.start_execution_log(
            run_id=current_task.task_id,
            session_id=session.session_id,
            metadata={
                "started_at": current_task.started_at,
                "excel_filename": os.path.basename(session.excel_path) if session.excel_path else "",
                "tester_name": getattr(session.workspace, "tester_name", "") if session.workspace else "",
                "test_version": getattr(session.workspace, "test_version", "") if session.workspace else "",
            },
            # 项目会话直接写入项目目录；未绑定项目时沿用工作区归档开关语义
            root_dir=_session_execution_log_write_root(session, log_base),
        )
    except Exception as log_err:
        print(f"[WARN] 初始化执行日志失败: {log_err}")
    ssh = None
    executor = None
    cases = None  # 保持外层引用，用于异常时同步部分结果
    results = None
    _history_saved = False

    try:
        from app.core.executor_adapter import ExecutorAdapter
        from app.core.ssh_manager import SSHManager

        ssh_config = session.ssh_config
        workspace = session.workspace

        # 连接前检查是否已被停止
        if session._stop_requested:
            current_task.mark_stopped("执行已被用户停止")
            await manager.broadcast({"type": "execution_stopped", "message": "执行已被用户停止"})
            return

        # 连接 SSH（同步阻塞，放到线程池避免卡事件循环）
        ssh = SSHManager(ssh_config)
        import asyncio
        loop = asyncio.get_event_loop()
        connected = await loop.run_in_executor(None, ssh.connect)
        if not connected:
            current_task.mark_failed("SSH 连接失败，请检查 SSH 配置或目标设备状态")
            session.ssh_status = SSHStatus(
                connected=False,
                tested=True,
                mode=ssh_config.login_mode,
                message=ssh.last_error or "SSH 连接失败",
            )
            await manager.send_log(f"SSH 连接失败：{ssh.last_error}", "error")
            await manager.broadcast({
                "type": "execution_stopped",
                "message": f"SSH 连接失败：{ssh.last_error}",
            })
            return

        session.ssh_status = SSHStatus(
            connected=True,
            tested=True,
            mode=ssh_config.login_mode,
            message="执行前 SSH 登录成功",
        )
        current_task.mark_running()
        await manager.send_log("SSH 连接成功", "info")

        # 创建执行器（per-session log_dir；绑定项目时落在项目目录下）
        log_dir = _session_case_log_dir(session)
        # 获取 AI 服务（如已启用）——安全降级：AI 不可用不影响执行
        ai_svc = None
        try:
            ai_svc = _get_ai_service(session)
        except Exception:
            pass
        # 项目外壳里的判据配置：test.criteria（界面表单内联）优先，
        # 否则回落 test.profile 文件引用；两者都空 = defaults
        profile_ref = ""
        board_path = ""
        project_id = getattr(session, "project_id", "") or ""
        if project_id:
            try:
                from app.core import creator_store, profile_schema
                proj = creator_store.get_project(project_id) or {}
                test_block = proj.get("test") or {}
                profile_ref = profile_schema.project_criteria_ref(proj)
                board_path = test_block.get("board", "") or ""
                # 内联判据里自带 board 段时，不再额外读板卡文件
                if isinstance(profile_ref, dict) and isinstance(profile_ref.get("board"), dict):
                    board_path = ""
            except Exception:
                profile_ref = ""
                board_path = ""
        # 图片 / 日志目录由后端按前端 IP + 测试用例名称自动生成，无需前端配置路径
        image_base = _session_image_base(session)
        log_base = _session_log_base(session)
        executor = ExecutorAdapter(
            ssh, manager, workspace=workspace, log_dir=log_dir,
            ai_service=ai_svc,
            ai_parsed_steps=getattr(session, 'ai_parsed_steps', None),
            profile=profile_ref,
            board=board_path,
            image_base=image_base,
            log_base=log_base,
        )
        session.executor = executor

        # SSH 连接期间收到停止指令：不再启动任何用例，直接收尾
        if session._stop_requested or executor._stop:
            executor.stop()
            current_task.mark_stopped("执行已被用户强制停止")
            await manager.send_log("执行已被用户强制停止", "warning")
            await manager.broadcast({
                "type": "execution_stopped",
                "message": "执行已被用户强制停止",
            })
            return

        # 转换用例
        cases = [TestCase(**c) for c in session.test_cases]
        results = await executor.execute_all(cases)

        # 保留每条用例的完整实际输出，供手动「AI 重新判定」使用原始日志。
        # 注意 actual_result 回写的是给人看的证据摘要，不能用于 AI 判定输入。
        selected_cases = [c for c in cases if c.selected]
        session.case_outputs = {
            (c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}"): r.actual_output
            for c, r in zip(selected_cases, results)
            if r.actual_output
        }

        # 失败用例的 Bug 描述交给 AI 生成；AI 未启用/失败时回退到判定理由。
        # 工作区关闭「生成 BugList」时 Bug 描述不会被使用，跳过 AI 生成。
        failed_for_bug = [
            c for c in cases if (c.status or "").strip().lower() == "fail"
        ]
        generate_bug_list = bool(
            getattr(workspace, "generate_bug_list", True)
        )
        if failed_for_bug and generate_bug_list:
            try:
                generated = await _generate_ai_bug_descriptions(ai_svc, cases)
                if generated:
                    await manager.send_log(
                        f"AI 已为 {generated}/{len(failed_for_bug)} 条失败用例生成 Bug 描述与 Severity",
                        "info",
                    )
                elif getattr(ai_svc, "enabled", False):
                    await manager.send_log(
                        "AI 未能生成 Bug 描述，将使用判定理由作为描述", "warning"
                    )
            except Exception as bug_desc_err:
                await manager.send_log(
                    f"AI 生成 Bug 描述失败（不影响执行结果）: {bug_desc_err}", "warning"
                )

        # 本次实际执行过的用例 key：结果同步与工作簿回写都只作用于这些用例，
        # 未勾选用例的行（尤其备注日志）保持原内容。
        executed_keys = {
            c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}"
            for c, _ in zip(selected_cases, results)
        }
        # 将执行结果同步回 session，确保下次执行/查询能看到最新结果
        _sync_cases_to_state(session, cases, executed_keys)

        # 保存结果
        if session.excel_path:
            from app.core.excel_handler import ExcelHandler

            handler = ExcelHandler()
            handler.load(session.excel_path)
            # 执行阶段只回写本次真正执行过的用例结果；未勾选用例的 BUG 列
            # 必须保持原内容，不能因为本次没有 AI 判定而被清空
            # 执行阶段只回写用例结果；BugList 改为下载报告时生成
            # （见 /download/results），避免执行结束就改写工作簿
            handler.save_results(
                cases, session.excel_path,
                executed_case_keys=executed_keys,
            )

        current_task.completed_count = len(results)

        # 先确定结束态（写入 ended_at），再保存历史记录。
        # 若先保存再标记结束，保存时 ended_at 为空、status 仍是 running，
        # 会导致执行记录里的耗时恒为 0、状态显示为 running。
        stopped = bool(executor._stop or session._stop_requested)
        if stopped:
            current_task.mark_stopped("执行已被用户停止")
        else:
            current_task.mark_finished("执行完成", session.excel_path)

        # ---- 自动保存执行记录到 SQLite ----
        try:
            _save_run_to_history(session, current_task, cases, results)
            _history_saved = True
            await manager.send_log("执行记录已自动保存", "info")
        except Exception as history_err:
            await manager.send_log(f"保存执行记录失败（不影响执行结果）: {history_err}", "warning")

        # 广播结束事件
        if stopped:
            await manager.send_log("执行已被用户停止", "warning")
            await manager.broadcast({"type": "execution_stopped", "message": "执行已被用户停止"})
        else:
            await manager.send_execution_finished([r.model_dump() for r in results])

    except asyncio.CancelledError:
        # 用户点击停止：任务被直接 cancel，不再等待当前步骤 / 当前用例结束
        current_task.mark_stopped("执行已被用户强制停止")
        if not _history_saved and cases:
            try:
                _save_run_to_history(session, current_task, cases, results or [])
                _history_saved = True
            except Exception:
                pass
        try:
            await manager.send_log("执行已被用户强制停止", "warning")
            await manager.broadcast({
                "type": "execution_stopped",
                "message": "执行已被用户强制停止",
            })
        except Exception:
            pass
        raise
    except Exception as e:
        current_task.mark_failed(f"执行异常: {e}")
        # 异常时也尝试保存部分执行记录
        if not _history_saved and cases:
            try:
                _save_run_to_history(session, current_task, cases, results or [])
                _history_saved = True
            except Exception:
                pass
        await manager.send_log(f"执行异常: {e}", "error")
        await manager.broadcast({
            "type": "execution_stopped",
            "message": f"执行异常: {e}",
        })
    finally:
        # 先复位运行态，再做结果同步：同步中的异常绝不能让 is_running 卡在 True，
        # 否则用户结束一次测试后无法再启动下一次（提示"执行已在进行中"）。
        session.is_running = False
        session._stop_requested = False
        session.executor = None
        session.execution_task = None
        # 无论正常结束、用户停止、还是异常退出，都将已执行的结果同步回 state
        if cases:
            try:
                executed_keys = None
                if results is not None:
                    executed_keys = {
                        c.case_key
                        or f"{c.source_sheet}:{c.row_number}:{c.case_id}"
                        for c, _ in zip(selected_cases, results)
                    }
                _sync_cases_to_state(session, cases, executed_keys)
            except Exception as sync_err:
                print(f"[WARN] 同步执行结果到会话失败: {sync_err}")
        if ssh:
            try:
                ssh.disconnect()
            except Exception:
                pass

        # 关闭本次执行日志文件（无论正常结束、停止还是异常都保留已写内容）
        try:
            manager.end_execution_log(
                status=current_task.status or "finished",
                message=current_task.message or "",
            )
        except Exception as log_err:
            print(f"[WARN] 关闭执行日志失败: {log_err}")


_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _resolve_result_excel(session) -> str:
    """定位当前会话的结果 Excel。

    后端重启后 session 内存状态会丢失（excel_path 为空），
    此时回退到该会话上传目录中最近修改的 xlsx，保证仍可下载。
    返回绝对路径或空字符串。
    """
    path = session.excel_path or ""
    if path:
        abs_path = path if os.path.isabs(path) else os.path.join(_BACKEND_ROOT, path)
        if os.path.isfile(abs_path):
            return abs_path

    session_dir = os.path.join(_BACKEND_ROOT, "uploads", session.session_id)
    if not os.path.isdir(session_dir):
        return ""

    candidates = [
        os.path.join(session_dir, name)
        for name in os.listdir(session_dir)
        if name.lower().endswith(".xlsx") and not name.startswith("~$")
    ]
    if not candidates:
        return ""
    return max(candidates, key=os.path.getmtime)


_DATE_PREFIX_RE = re.compile(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})")


def _date_only_text(value) -> str:
    """测试日期只保留到天。

    兼容 ``2026-11-19 09:30:00`` / ``2026/11/19`` / ``2026年11月19日`` /
    Excel 日期单元格转成的 ``2026-11-19 00:00:00``，统一输出
    ``YYYY-MM-DD``；没有日期部分时原样返回（如仅填了年份）。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    match = _DATE_PREFIX_RE.match(text)
    if not match:
        return text
    year, month, day = match.groups()
    return f"{year}-{int(month):02d}-{int(day):02d}"


def _apply_session_case_edits(
    handler, session, sheet_names: Optional[List[str]] = None,
    case_keys: Optional[set] = None,
) -> int:
    """把会话中在线编辑的测试步骤 / 预期结果与恢复的日志覆盖到已加载的工作簿。

    下载结果时调用：下载副本会照常保存，因此无需在编辑接口里同步写入
    整个 Excel（大文件加载+保存可能耗时数秒）。已执行用例的「测试人员」
    与「测试日期」也会在这里用会话状态（或工作区配置）补全。
    ``sheet_names`` 非空时只覆盖这些用例表，其余表保留工作簿原有内容；
    ``case_keys`` 非空时进一步只覆盖这些用例，其它用例行保持原样。
    """
    from app.core.remarks import extract_log_section, strip_log_section

    marker = "--- 执行日志 ---"
    # 工作区配置的测试人员：下载结果时覆盖已执行用例的「测试人员」栏
    tester_name = str(
        getattr(getattr(session, "workspace", None), "tester_name", "") or ""
    ).strip()
    overrides = {}
    for sc in getattr(session, "test_cases", []) or []:
        if not isinstance(sc, dict):
            continue
        key = sc.get("case_key") or (
            f"{sc.get('source_sheet', '')}:"
            f"{sc.get('row_number', 0)}:{sc.get('case_id', '')}"
        )
        overrides[key] = {
            "case_id": sc.get("case_id") or "",
            "description": sc.get("description") or "",
            "test_steps": sc.get("test_steps") or "",
            "expected_result": sc.get("expected_result") or "",
            "remarks": sc.get("remarks") or "",
            "status": sc.get("status") or "",
            "judgment": sc.get("judgment") or "",
            "log_file": sc.get("log_file") or "",
            "tester": str(sc.get("tester") or "").strip(),
            "test_date": str(sc.get("test_date") or "").strip(),
        }

    applied = 0
    for tc in getattr(handler, "test_cases", []) or []:
        if sheet_names and (tc.source_sheet or "") not in sheet_names:
            continue
        key = tc.case_key or (
            f"{tc.source_sheet}:{tc.row_number}:{tc.case_id}"
        )
        if case_keys is not None and key not in case_keys:
            continue
        edit = overrides.get(key)
        if not edit:
            continue
        changed = False
        case_id = edit["case_id"].strip()
        if (
            case_id
            and (tc.case_id or "") != case_id
            and handler.update_case_id(key, case_id, save=False)
        ):
            changed = True
        description = edit["description"]
        if (
            (tc.description or "") != description
            and handler.update_content_field(key, "description", description, save=False)
        ):
            changed = True
        steps = edit["test_steps"]
        if (
            (tc.test_steps or "") != steps
            and handler.update_test_steps(key, steps, save=False)
        ):
            changed = True
        expected = edit["expected_result"]
        if (
            (tc.expected_result or "") != expected
            and handler.update_expected_result(key, expected, save=False)
        ):
            changed = True
        # 草稿箱恢复的日志 / 执行结果：写回备注，供下载时重新渲染或保留文字
        log_text = extract_log_section(edit.get("remarks") or "").strip()
        if log_text:
            existing = tc.remarks or ""
            base = strip_log_section(existing).strip() if marker in existing else existing.strip()
            target = (base + "\n" if base else "") + marker + "\n" + log_text
            if existing != target and handler.update_remarks(key, target, save=False):
                changed = True
        # 执行状态同样写回下载副本：日志草稿恢复的状态只在会话里，
        # 不写回的话下载结果仍显示重新上传的工作簿里的旧结果。
        status = str(edit.get("status") or "").strip()
        if status and status != str(tc.status or "").strip():
            if handler.update_case_status(key, status, save=False):
                changed = True
        # BUG 列的 AI 判定内容也随会话恢复结果一起带进下载副本
        judgment = str(edit.get("judgment") or "").strip()
        if judgment and judgment != str(tc.judgment or "").strip():
            if handler.update_judgment(key, judgment, save=False):
                changed = True
        # 已执行用例（有执行日志或状态非 NT）在下载副本中补全测试人员：
        # 优先用工作区配置的测试人员，未配置时退回会话里记录的测试人员。
        # 只看执行日志会漏掉「已判定但没有日志」的选中用例，导致下载后
        # 测试人一栏仍为空 / 仍是旧值。
        executed = bool(
            log_text
            or str(edit.get("log_file") or "").strip()
            or status.upper() not in ("", "NT")
        )
        target_tester = tester_name or str(edit.get("tester") or "").strip()
        if executed and target_tester:
            if str(tc.tester or "").strip() != target_tester:
                if handler.update_tester(key, target_tester, save=False):
                    changed = True
        # 「测试日期」精确到天：已执行用例优先取会话里的执行日期，
        # 会话没有记录（例如草稿恢复）时用已有日期，最后用当天日期；
        # 未执行用例只在已有日期带时间时规整为日期，不清空原有内容。
        existing = str(tc.test_date or "").strip()
        target = _date_only_text(edit.get("test_date")) or _date_only_text(existing)
        if executed and not target:
            target = datetime.now().strftime("%Y-%m-%d")
        if target and existing != target and handler.update_test_date(
            key, target, save=False
        ):
            changed = True
        if changed:
            applied += 1
    if applied:
        print(f"[INFO] 下载结果已应用 {applied} 条在线编辑的测试步骤 / 预期结果 / 恢复日志")
    return applied


def _build_statistics_data(session, handler) -> dict:
    """汇总执行数据，供 AI 填写「数据统计」页。"""
    from app.core.test_case import TestCase

    state_cases = session.test_cases or []
    if state_cases:
        cases = state_cases
    else:
        cases = [tc.model_dump() for tc in handler.test_cases]

    def _status_key(value) -> str:
        raw = str(value or "").strip().upper()
        if raw == "PASS":
            return "pass"
        if raw == "FAIL":
            return "fail"
        if raw in ("BLOCK", "HWMISMATCH"):
            # 硬件不匹配结论不算数，按阻塞计入，不占用 Fail
            return "block"
        if raw == "NA":
            return "na"
        if raw == "REVIEW":
            return "review"
        # Unresolved 与其它未知状态按未执行处理，避免虚增执行数
        return "nt"

    def _field(case, key, default=""):
        if isinstance(case, TestCase):
            return getattr(case, key, default) or default
        return case.get(key, default) or default

    def _rate(numerator, denominator) -> float:
        return round(numerator / denominator * 100, 1) if denominator else 0.0

    sheet_order: List[str] = []
    sheet_stats: dict = {}
    totals = {
        "total": 0, "pass": 0, "fail": 0, "block": 0,
        "na": 0, "nt": 0, "review": 0,
    }
    failures = []
    severity_dist: dict = {}

    for case in cases:
        sheet = _field(case, "source_sheet", "未分类") or "未分类"
        if sheet not in sheet_stats:
            sheet_stats[sheet] = {
                "sheet": sheet, "total": 0, "pass": 0, "fail": 0,
                "block": 0, "na": 0, "nt": 0, "review": 0,
            }
            sheet_order.append(sheet)
        row = sheet_stats[sheet]
        key = _status_key(_field(case, "status"))
        row["total"] += 1
        row[key] += 1
        totals["total"] += 1
        totals[key] += 1

        if key == "fail" and len(failures) < 20:
            reason = _field(case, "ai_reason")
            if not reason:
                actual = str(_field(case, "actual_result")).strip()
                lines = [ln.strip() for ln in actual.splitlines() if ln.strip()]
                if lines and lines[0] in ("Pass", "Fail", "NT", "Block", "NA", "Review"):
                    lines = lines[1:]
                reason = lines[0] if lines else _field(case, "remarks")
            failures.append({
                "case_id": _field(case, "case_id"),
                "sheet": sheet,
                "description": _field(case, "description"),
                "reason": reason,
                "severity": _field(case, "bug_severity") or "待评估",
            })
            severity = _field(case, "bug_severity") or "待评估"
            severity_dist[severity] = severity_dist.get(severity, 0) + 1

    sheet_rows = []
    for sheet in sheet_order:
        row = sheet_stats[sheet]
        executed = row["total"] - row["nt"] - row["na"]
        row.update({
            "executed": executed,
            "execute_rate": _rate(executed, row["total"]),
            "pass_rate": _rate(row["pass"], executed),
            "fail_rate": _rate(row["fail"], executed),
            "block_rate": _rate(row["block"], executed),
        })
        sheet_rows.append(row)

    executed = totals["total"] - totals["nt"] - totals["na"]
    totals.update({
        "executed": executed,
        "execute_rate": _rate(executed, totals["total"]),
        "pass_rate": _rate(totals["pass"], executed),
        "fail_rate": _rate(totals["fail"], executed),
        "block_rate": _rate(totals["block"], executed),
    })

    workspace = session.workspace
    task = session.current_task
    duration_seconds = 0.0
    if getattr(task, "started_at", None) and getattr(task, "ended_at", None):
        try:
            duration_seconds = (
                datetime.fromisoformat(task.ended_at)
                - datetime.fromisoformat(task.started_at)
            ).total_seconds()
        except Exception:
            duration_seconds = 0.0

    ssh_config = session.ssh_config
    environment = ""
    if getattr(ssh_config, "host", ""):
        environment = f"{ssh_config.host}:{ssh_config.port}"
        if getattr(ssh_config, "username", ""):
            environment = f"{ssh_config.username}@{environment}"

    test_date = ""
    if getattr(task, "ended_at", None):
        test_date = str(task.ended_at)[:10]
    if not test_date:
        for case in cases:
            test_date = str(_field(case, "test_date")).strip()[:10]
            if test_date:
                break
    if not test_date:
        test_date = datetime.now().strftime("%Y-%m-%d")

    workbook = os.path.splitext(
        os.path.basename(handler.file_path or session.excel_path or "")
    )[0]

    return {
        "workbook": workbook,
        "tester": getattr(workspace, "tester_name", "") or "",
        "version": getattr(workspace, "test_version", "") or "",
        "test_date": test_date,
        "environment": environment,
        "duration_seconds": duration_seconds,
        "sheets": sheet_order,
        "sheet_rows": sheet_rows,
        "failures": failures,
        "severity_dist": severity_dist,
        **totals,
    }


def _sync_bug_list_for_download(session, handler) -> tuple:
    """下载报告时把失败用例登记到 BugList统计 页，返回 ``(条目总数, 新增条数)``。

    BugList 只在下载时生成：执行阶段不再写回工作簿，保证上传的工作簿在
    下载报告前保持原样。Tester 列统一取工作区配置的 ``tester_name``，
    未配置时才回退到用例自带的测试人员。是否调用本函数由工作区配置的
    ``generate_bug_list`` 决定。
    """
    from app.core.bug_list import sync_failed_cases_to_bug_list

    cases: List[TestCase] = []
    for sc in getattr(session, "test_cases", []) or []:
        if not isinstance(sc, dict):
            continue
        try:
            cases.append(TestCase(**sc))
        except Exception:
            continue

    failed = [c for c in cases if (c.status or "").strip().lower() == "fail"]
    if not failed:
        return len(handler.bug_list), 0

    workspace = getattr(session, "workspace", None)
    tester = str(getattr(workspace, "tester_name", "") or "").strip()
    version = str(getattr(workspace, "test_version", "") or "").strip()
    merged, added = sync_failed_cases_to_bug_list(
        cases,
        handler.bug_list,
        tester=tester,
        version=version,
    )
    handler.save_bug_list(merged)
    return len(merged), added


@router.get("/download/results")
async def download_results(
    request: Request,
    regenerate_stats: bool = Query(
        True, description="是否由 AI 重新生成「数据统计」页内容"
    ),
    sheets: Optional[List[str]] = Query(
        None, description="只导出指定用例表；为空时导出完整工作簿"
    ),
    case_keys: Optional[List[str]] = Query(
        None,
        description=(
            "只覆盖这些用例（case_key 唯一标识）；其它用例与工作表保留原内容。"
            "非空时忽略 sheets，且不重新生成数据统计页 / 不更新 BugList"
        ),
    ),
    progress_token: str = Query(
        "", description="前端生成的下载进度标识，用于通过 WebSocket 推送导出进度"
    ),
):
    """下载结果 Excel

    备注列始终附带实际执行日志：按工作区配置的 ``log_remark_mode`` 输出，
    ``image`` 渲染为终端图片（分辨率/尺寸取自工作区配置），``text`` 保留日志文字。
    regenerate_stats=True 时由 AI 重新生成「数据统计」页的测试基本信息、
    质量/效率目标和测试总结（每次都调用 AI 重新生成）；
    False 时保留工作簿中已有的统计页内容，直接导出。
    传 ``sheets`` 时只更新这些用例表的执行结果、日志图片与用例截图，
    其它工作表以及「数据统计」页保留工作簿原有内容，下载文件仍包含全部工作表。
    传 ``case_keys`` 时只覆盖这些用例对应的行，其它用例、工作表、「数据统计」
    页与 BugList 全部保留工作簿原有内容（优先于 ``sheets``）。
    失败用例在生成下载副本时登记到 BugList统计 页（Tester 取工作区配置），
    工作区配置 ``generate_bug_list=False`` 时跳过登记；原结果文件不受影响，
    执行阶段不再写回 BugList。
    已执行用例的「测试人员 / 测试日期」也会在下载副本中补全。
    传 ``progress_token`` 时通过 WebSocket 推送 ``download_progress`` 消息，
    前端可显示当前处理到哪条用例；导出在后台线程执行，不阻塞进度推送。
    原结果文件不受影响。
    """
    session = request.state.session
    path = _resolve_result_excel(session)
    if not path:
        raise HTTPException(
            status_code=404,
            detail="当前会话没有可下载的结果文件，请重新上传用例并执行后再下载",
        )
    # 恢复成功后写回，后续请求不再重复查找
    session.excel_path = path

    filename = os.path.basename(path)
    download_name = filename

    # 直接调用（单测）时未显式传 sheets 会拿到 Query 默认对象，归一化为 None
    if not isinstance(sheets, list):
        sheets = None
    # 同理归一化 case_keys；空白值直接丢弃，重复 key 去重
    requested_case_keys: List[str] = []
    if isinstance(case_keys, list):
        for key in case_keys:
            value = str(key or "").strip()
            if value and value not in requested_case_keys:
                requested_case_keys.append(value)

    # 生成下载副本：日志渲染为图片、用例截图嵌入「备注」列
    from app.core.excel_handler import ExcelHandler

    tmp_dir = tempfile.mkdtemp(prefix="results_export_")
    tmp_path = os.path.join(tmp_dir, filename)
    handler = ExcelHandler()
    selected_sheets: List[str] = []
    # 只覆盖选中用例时，这些 case_key 是唯一允许写入下载副本的行
    selected_case_keys: set = set()
    # 下载时登记 BugList 的结果，保存成功后同步到会话（失败回退原文件时不生效）
    bug_sync = {"total": 0, "added": 0}

    loop = asyncio.get_running_loop()
    # 直接调用（单测）时参数可能是 Query 默认对象，只在字符串时视为有效 token
    token = progress_token.strip() if isinstance(progress_token, str) else ""

    # 进度节流：逐用例回调每个阶段最多 196 次，逐条推送到前端只会让
    # 进度条消息排队积压；同一阶段内最多每 100ms 推送一条，阶段切换、
    # 保存与完成消息始终推送，保证进度条能看到阶段变化与最终状态。
    progress_interval = 0.1
    always_phase = {"prepare", "save", "done", "stats"}
    last_progress = {"phase": "", "at": 0.0}

    def _notify_progress(
        current: int,
        total: int,
        case_id: str = "",
        *,
        message: str,
        phase: str,
        case_current: int = 0,
        case_total: int = 0,
        done: bool = False,
    ) -> None:
        """推送导出进度；可能在线程池中调用，需线程安全地调度到事件循环。"""
        if not token:
            return
        if phase not in always_phase:
            now = time.monotonic()
            if (
                phase == last_progress["phase"]
                and now - last_progress["at"] < progress_interval
            ):
                return
            last_progress["phase"] = phase
            last_progress["at"] = now
        try:
            future = asyncio.run_coroutine_threadsafe(
                session.ws_manager.send_download_progress(
                    token,
                    current,
                    total,
                    case_id=case_id,
                    phase=phase,
                    message=message,
                    case_current=case_current,
                    case_total=case_total,
                    done=done,
                ),
                loop,
            )
            # 消费异常，避免 asyncio 打印「exception was never retrieved」
            future.add_done_callback(
                lambda f: None if f.cancelled() else f.exception()
            )
        except Exception:
            # 进度推送只是辅助信息，失败不影响导出
            pass

    def _prepare_export() -> int:
        """在线程池中完成耗时的日志图片 / 用例截图嵌入，返回进度总量。"""
        nonlocal selected_sheets, selected_case_keys, download_name
        handler.load(path)
        if requested_case_keys:
            requested_set = set(requested_case_keys)
            matched_cases: List[TestCase] = []
            for tc in handler.test_cases:
                key = tc.case_key or (
                    f"{tc.source_sheet}:{tc.row_number}:{tc.case_id}"
                )
                if key in requested_set:
                    selected_case_keys.add(key)
                    matched_cases.append(tc)
            missing = [
                key for key in requested_case_keys
                if key not in selected_case_keys
            ]
            if missing:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "以下用例不在当前结果文件中："
                        + "、".join(missing[:10])
                        + ("…" if len(missing) > 10 else "")
                    ),
                )
            # 本次只修改选中用例所在的工作表；其它工作表整表保持不变
            for tc in matched_cases:
                sheet = tc.source_sheet or ""
                if sheet and sheet not in selected_sheets:
                    selected_sheets.append(sheet)
            stem = os.path.splitext(filename)[0]
            download_name = f"{stem}_选中{len(matched_cases)}条用例.xlsx"
        elif sheets:
            requested = [str(name or "").strip() for name in sheets]
            requested = [name for name in requested if name]
            available = handler.ordered_test_sheet_names(handler.workbook)
            unknown = sorted({name for name in requested if name not in available})
            if unknown:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "用例表不存在：" + "、".join(unknown)
                        + "。可选用例表：" + ("、".join(available) or "无")
                    ),
                )
            # 去重；只修改这些用例表，其它工作表保留工作簿原有内容
            selected_sheets = []
            for name in requested:
                if name not in selected_sheets:
                    selected_sheets.append(name)
            if not selected_sheets:
                raise HTTPException(status_code=400, detail="请至少选择一个用例表")
            stem = os.path.splitext(filename)[0]
            download_name = f"{stem}_{'-'.join(selected_sheets)}.xlsx"

        # 把当前会话中在线编辑的测试步骤 / 预期结果带入下载副本
        _apply_session_case_edits(
            handler, session, selected_sheets or None,
            selected_case_keys or None,
        )
        # 兼容旧结果文件：BUG 列不再保留 AI 证据行
        handler.strip_evidence_from_judgment(
            selected_sheets or None, selected_case_keys or None,
        )

        # 下载报告时才登记 BugList：失败用例写入下载副本的 BugList统计 页，
        # 测试人员取工作区配置，不修改原结果文件。
        # 只覆盖选中用例时，BugList 属于「其它内容」，保持原样不做登记；
        # 工作区关闭「生成 BugList」时同样跳过登记。
        generate_bug_list = bool(
            getattr(getattr(session, "workspace", None), "generate_bug_list", True)
        )
        if not selected_case_keys and generate_bug_list:
            try:
                bug_sync["total"], bug_sync["added"] = _sync_bug_list_for_download(
                    session, handler
                )
                if bug_sync["added"] or bug_sync["total"]:
                    print(
                        f"[INFO] 下载报告已登记 BugList：新增 {bug_sync['added']} 条，"
                        f"当前共 {bug_sync['total']} 条"
                    )
            except Exception as bug_err:
                # BugList 只是报告的一部分，生成失败不影响结果文件下载
                print(f"[WARN] 下载报告登记 BugList 失败: {bug_err}")

        # 图片统一保存在后端：按前端 IP + 当前测试用例名称定位
        image_base = _session_image_base(session)

        log_offsets: dict = {}
        workspace = session.workspace
        log_mode = (
            getattr(workspace, "log_remark_mode", "image") or "image"
        ).strip().lower()
        if log_mode not in ("image", "text"):
            log_mode = "image"

        def _workspace_int(name: str, default: int, low: int, high: int) -> int:
            raw = getattr(workspace, name, default)
            try:
                # 0 是有效值（如留白 / 间距设为 0），只有缺失或空值才回退默认
                value = default if raw in (None, "") else int(raw)
            except (TypeError, ValueError):
                value = default
            return max(low, min(high, value))

        # 「备注」列图片排版（工作区配置可调）：四周留白 / 多图间距（px）
        remark_pad = _workspace_int(
            "remark_image_padding", ExcelHandler.REMARK_IMAGE_PAD, 0, 60)
        remark_gap = _workspace_int(
            "remark_image_gap", ExcelHandler.REMARK_IMAGE_GAP, 0, 100)

        # 进度以「用例 × 阶段」为总量：日志图片 + 用例截图
        def _case_in_scope(tc: TestCase) -> bool:
            if tc.row_number <= 0:
                return False
            if selected_sheets and (tc.source_sheet or "") not in selected_sheets:
                return False
            if selected_case_keys:
                key = tc.case_key or (
                    f"{tc.source_sheet}:{tc.row_number}:{tc.case_id}"
                )
                return key in selected_case_keys
            return True

        target_cases = [tc for tc in handler.test_cases if _case_in_scope(tc)]
        case_total = len(target_cases)
        # 日志阶段在两种模式下都会执行（图片 / 文本框），各自推送进度
        phase_count = 1 + (1 if image_base else 0)
        grand_total = max(1, case_total * phase_count)

        if log_mode == "image":
            # 先清掉上次嵌入的旧图片与文字日志文本框，再放日志图片与用例截图，
            # 避免叠加；只覆盖选中用例时，其它用例备注里的旧内容保持原样
            handler.clear_result_images(
                selected_sheets or None, selected_case_keys or None,
            )
            handler.clear_log_text_boxes(
                selected_sheets or None, selected_case_keys or None,
            )
            # 「BUG」列已不再写证据行，图片高亮所需的证据从会话状态取
            evidence_by_key = {}
            line_evidence_by_key = {}
            for sc in getattr(session, "test_cases", []) or []:
                if not isinstance(sc, dict):
                    continue
                key = sc.get("case_key") or (
                    f"{sc.get('source_sheet', '')}:"
                    f"{sc.get('row_number', '')}:{sc.get('case_id', '')}"
                )
                # 按行号手动选择优先：传行标识给图片渲染，按原始行号精确高亮，
                # 不再使用内容快照，避免重复内容的其它行也被高亮。
                manual_lines = list(sc.get("manual_evidence_lines") or [])
                if manual_lines:
                    line_evidence_by_key[key] = manual_lines
                    continue
                # 手动内容选择优先，非空时覆盖 AI 证据
                evidence = sc.get("manual_evidence") or sc.get("ai_evidence") or []
                if not evidence:
                    continue
                evidence_by_key[key] = list(evidence)
            log_offsets = handler.embed_log_images(
                max_width=_workspace_int("log_image_display_width", 320, 100, 800),
                max_height=_workspace_int("log_image_max_height", 520, 120, 1200),
                render_width=_workspace_int("log_image_render_width", 400, 200, 1200),
                full_text=bool(getattr(workspace, "log_image_full_text", False)),
                full_text_scale=_workspace_int(
                    "log_image_full_text_scale", 100, 10, 100),
                max_lines=_workspace_int("log_remark_max_lines", 0, 0, 1000000),
                evidence_by_key=evidence_by_key,
                line_evidence_by_key=line_evidence_by_key,
                sheet_names=selected_sheets or None,
                case_keys=selected_case_keys or None,
                pad=remark_pad,
                gap=remark_gap,
                progress_callback=lambda current, total, case_id: _notify_progress(
                    current,
                    grand_total,
                    case_id,
                    message="正在渲染日志图片",
                    phase="log",
                    case_current=current,
                    case_total=total,
                ),
            )
        else:
            # 文字版日志：在「备注」单元格里创建文本框，放入完整日志。
            # 先清掉上次嵌入的日志图片，再把文本移进文本框（单元格不再保留
            # 那串日志文字，避免同一份日志显示两遍）。
            handler.clear_result_images(
                selected_sheets or None, selected_case_keys or None,
            )
            handler.embed_log_text_boxes(
                width=_workspace_int("log_text_box_width", 360, 160, 800),
                pad=remark_pad,
                max_lines=_workspace_int(
                    "log_remark_max_lines", 0, 0, 1000000),
                sheet_names=selected_sheets or None,
                case_keys=selected_case_keys or None,
                progress_callback=lambda current, total, case_id: _notify_progress(
                    current,
                    grand_total,
                    case_id,
                    message="正在写入日志文本框",
                    phase="log",
                    case_current=current,
                    case_total=total,
                ),
            )

        if image_base:
            # 旧布局图片目录没有 Sheet 维度：同一 case_id 在多个 Sheet 重复时，
            # 只有本会话实际执行过的用例才嵌入，避免图片串到没执行的 Sheet。
            executed_keys = set()
            for sc in getattr(session, "test_cases", []) or []:
                if not isinstance(sc, dict):
                    continue
                status = str(sc.get("status") or "").strip().upper()
                if status in ("", "NT"):
                    continue
                executed_keys.add(
                    str(sc.get("case_key") or (
                        f"{sc.get('source_sheet', '')}:"
                        f"{sc.get('row_number', '')}:{sc.get('case_id', '')}"
                    ))
                )
            image_offset = case_total
            handler.embed_case_images(
                image_base,
                start_offsets=log_offsets,
                remove_existing=False,
                executed_keys=executed_keys,
                sheet_names=selected_sheets or None,
                case_keys=selected_case_keys or None,
                pad=remark_pad,
                gap=remark_gap,
                progress_callback=lambda current, total, case_id: _notify_progress(
                    image_offset + current,
                    grand_total,
                    case_id,
                    message="正在嵌入用例截图",
                    phase="image",
                    case_current=current,
                    case_total=total,
                ),
            )

        return grand_total

    try:
        _notify_progress(0, 1, message="正在准备工作簿", phase="prepare")
        grand_total = await asyncio.to_thread(_prepare_export)

        # 勾选「重新生成统计页内容」时由 AI 填写「数据统计」页的
        # 测试基本信息/质量目标/测试总结；未勾选则保留工作簿已有内容。
        # 失败只影响这三栏，不影响结果文件下载。
        # 只更新部分用例表时「数据统计」页不在修改范围内，保持原样。
        if (
            regenerate_stats
            and not selected_sheets
            and not selected_case_keys
            and handler.find_statistics_sheet_name()
        ):
            _notify_progress(
                grand_total, grand_total,
                message="正在生成数据统计页内容", phase="stats",
            )
            try:
                stats_data = _build_statistics_data(session, handler)
                if stats_data.get("executed"):
                    ai_svc = _get_ai_service(session)
                    if getattr(ai_svc, "enabled", False):
                        # 统计页文案需汇总多个 Sheet 的执行数据，给模型留足生成时间；
                        # 所有 AI 调用不做缓存，这里始终是重新生成的内容
                        ai_result = await asyncio.wait_for(
                            ai_svc.generate_test_statistics(
                                stats_data, force_refresh=True
                            ),
                            timeout=120,
                        )
                        if ai_result and not ai_result.get("_error"):
                            filled = handler.fill_statistics_summary(
                                basic_info=ai_result.get("basic_info", ""),
                                quality_goal=ai_result.get("quality_goal", ""),
                                summary=ai_result.get("summary", ""),
                            )
                            if filled:
                                print(
                                    "[INFO] 数据统计页已由 AI 填写: "
                                    + "、".join(filled)
                                )
                        elif ai_result:
                            print(
                                "[WARN] 数据统计页 AI 填写失败: "
                                + str(ai_result.get("_error"))
                            )
            except Exception as stats_err:
                print(f"[WARN] 数据统计页 AI 填写失败: {stats_err}")

        _notify_progress(
            grand_total, grand_total,
            message="正在保存工作簿", phase="save",
        )
        await asyncio.to_thread(handler.save, tmp_path)
        # 下载副本保存成功后，把本次登记结果同步到会话，供前端 BugList 页签展示
        if bug_sync["added"] or bug_sync["total"]:
            session.bug_list = list(handler.bug_list)
            session.bug_sheet = handler.bug_sheet_name
        _notify_progress(
            grand_total, grand_total,
            message="导出完成", phase="done", done=True,
        )
    except HTTPException:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        # 下载副本生成失败时回退为原始结果文件（仅缺少嵌图 / 统计页），
        # 避免用户拿不到任何文件
        print(f"[WARN] 生成下载副本失败，回退原始结果文件: {exc}")
        return FileResponse(path, filename=filename)
    finally:
        await asyncio.to_thread(handler.close)

    return FileResponse(
        tmp_path,
        filename=download_name,
        background=BackgroundTask(shutil.rmtree, tmp_dir, True),
    )


# =========================================================================
# 执行历史自动保存
# =========================================================================


def _save_run_to_history(session, task, cases, results):
    """将执行记录保存到 SQLite 历史数据库。同步调用，失败不阻塞执行。"""
    from app.core.history_store import get_history_store

    store = get_history_store()
    workspace = session.workspace
    excel_filename = os.path.basename(session.excel_path) if session.excel_path else ""

    executed_cases = [c for c in cases if c.selected]
    total = len(executed_cases)
    pass_count = sum(1 for c in executed_cases if (c.status or "").upper() == "PASS")
    fail_count = sum(1 for c in executed_cases if (c.status or "").upper() == "FAIL")
    block_count = sum(1 for c in executed_cases if (c.status or "").upper() == "BLOCK")
    na_count = sum(1 for c in executed_cases if (c.status or "").upper() == "NA")
    nt_count = sum(1 for c in executed_cases if (c.status or "").upper() == "NT")
    review_count = sum(1 for c in executed_cases if (c.status or "").upper() == "REVIEW")
    pass_rate = round(pass_count / total * 100, 1) if total > 0 else 0
    # 本次执行所用的用例版本：执行开始时已定格到 session，避免中途切换版本导致回写错版
    case_version = getattr(session, "case_version", "") or ""

    sheets = list(dict.fromkeys(c.source_sheet for c in executed_cases if c.source_sheet))

    # 计算耗时；ended_at 缺失时用当前时间兜底，避免历史记录出现 0 耗时
    started_at = task.started_at or datetime.now().isoformat()
    ended_at = task.ended_at
    if not ended_at:
        ended_at = datetime.now().isoformat()
    duration = 0.0
    try:
        t_start = datetime.fromisoformat(started_at)
        t_end = datetime.fromisoformat(ended_at)
        duration = max((t_end - t_start).total_seconds(), 0.0)
    except Exception:
        pass

    # 只有终态才写库；非终态（starting/running 等）按是否请求停止兜底映射
    status = task.status or "finished"
    if status not in ("finished", "stopped", "failed"):
        status = "stopped" if getattr(session, "_stop_requested", False) else "finished"

    project_id = getattr(session, "project_id", "") or ""
    # 绑定项目的执行把结果工作簿另存一份到项目目录（uploads 下的临时文件会被清理），
    # 历史记录里的 excel_path 指向项目内副本，随项目保留 / 删除。
    retained_excel_path = session.excel_path or ""
    if project_id and retained_excel_path:
        try:
            from app.core import creator_store

            if (creator_store.project_exists(project_id)
                    and os.path.isfile(retained_excel_path)):
                run_dir = os.path.join(
                    creator_store.test_runs_dir(project_id), str(task.task_id)
                )
                os.makedirs(run_dir, exist_ok=True)
                target = os.path.join(
                    run_dir, os.path.basename(retained_excel_path)
                )
                shutil.copy2(retained_excel_path, target)
                retained_excel_path = target
        except Exception as retain_err:
            print(f"[WARN] 保存项目结果文件副本失败: {retain_err}")

    run_data = {
        "run_id": task.task_id,
        "session_id": session.session_id,
        "project_id": project_id,
        "case_version": case_version,
        "status": status,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": duration,
        "excel_filename": excel_filename,
        "excel_path": retained_excel_path,
        "sheets_used": ",".join(sheets),
        "tester_name": getattr(workspace, "tester_name", "") if workspace else "",
        "test_version": getattr(workspace, "test_version", "") if workspace else "",
        "total_count": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "block_count": block_count,
        "na_count": na_count,
        "nt_count": nt_count,
        "review_count": review_count,
        "pass_rate": pass_rate,
    }

    from app.core.remarks import build_remark_from_case

    run_id = run_data["run_id"]
    # 执行结果按选中用例的顺序返回，按位置一一对应；不能用 case_id 建映射：
    # 不同 Sheet 可能使用相同 case_id（未填 ID 的用例还统一是 N/A），按 ID
    # 匹配会让所有同名用例都取到同一条结果，历史记录里出现别的用例的日志。
    result_list = list(results or [])
    case_results = []
    for index, c in enumerate(executed_cases):
        r = result_list[index] if index < len(result_list) else None
        case_results.append({
            "run_id": run_id,
            "case_id": c.case_id,
            "case_key": c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}",
            "source_sheet": c.source_sheet,
            "row_number": c.row_number,
            "description": c.description,
            "test_steps": c.test_steps,
            "expected_result": c.expected_result,
            "prerequisites": c.prerequisites,
            "priority": c.priority,
            "status": c.status or "NT",
            "actual_result": c.actual_result or "",
            "match_reason": r.match_reason if r else "",
            "remarks": build_remark_from_case(c),
            "log_file": r.log_file if r else "",
            "duration_seconds": r.duration if r else 0,
            "tester": c.tester or "",
            "test_version": c.test_version or "",
            "test_date": c.test_date or "",
        })

    store.save_run(run_data, case_results)


@router.post("/files/push")
async def push_file_to_board(request: Request, file: UploadFile = File(...), remote_path: str = ""):
    """上传本地文件并通过 SSH 推送到板端指定路径。"""
    session = request.state.session
    ssh_config = session.ssh_config

    if not ssh_config or not ssh_config.host:
        raise HTTPException(status_code=400, detail="请先配置 SSH 连接")
    if not remote_path:
        raise HTTPException(status_code=400, detail="请指定板端目标路径")

    safe_name = os.path.basename(file.filename or "upload_file")
    local_path = os.path.join("uploads", session.session_id, "push_" + safe_name)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    content = await file.read()
    with open(local_path, "wb") as f:
        f.write(content)

    try:
        result = await _scp_to_board(ssh_config, local_path, remote_path, safe_name)
    finally:
        try:
            os.remove(local_path)
        except Exception:
            pass
    return result


class PushLocalRequest(BaseModel):
    """从 PC 本地路径推送文件/目录到板端。"""
    local_path: str
    remote_path: str


class CopyToSoRequest(BaseModel):
    """推送完成后，在板端将文件复制到运行 so 路径。"""
    source_path: str
    so_path: str
    board_type: str = "linux"  # "linux" or "qnx"


@router.post("/files/push-local")
async def push_local_to_board(request: Request, payload: PushLocalRequest):
    """从 PC 本地路径（文件或目录）推送到板端指定路径。"""
    session = request.state.session
    ssh_config = session.ssh_config

    if not ssh_config or not ssh_config.host:
        raise HTTPException(status_code=400, detail="请先配置 SSH 连接")
    if not payload.local_path:
        raise HTTPException(status_code=400, detail="请指定本地路径")
    if not payload.remote_path:
        raise HTTPException(status_code=400, detail="请指定板端目标路径")
    if not os.path.exists(payload.local_path):
        raise HTTPException(status_code=400, detail=f"本地路径不存在: {payload.local_path}")

    return await _scp_to_board(
        ssh_config, payload.local_path, payload.remote_path,
        os.path.basename(payload.local_path),
        is_dir=os.path.isdir(payload.local_path),
    )


async def _scp_to_board(ssh_config, local_path: str, remote_path: str, filename: str, is_dir: bool = False):
    """上传文件或目录到板端。

    优先复用已建立的连接走 SFTP（直连/跳板机均适用，不依赖 sshpass），
    连接不可用或板端未启用 SFTP 时由 ``upload_file`` 自动回退 scp。
    """
    import asyncio
    import shlex

    loop = asyncio.get_event_loop()

    # 确保板端目标目录存在
    from app.core.ssh_manager import SSHManager
    ssh = SSHManager(ssh_config)
    connected = await loop.run_in_executor(None, ssh.connect)
    if not connected:
        raise HTTPException(status_code=400, detail=f"SSH 连接失败: {ssh.last_error}")

    target_path = remote_path
    if remote_path.endswith("/"):
        target_path = remote_path + filename

    try:
        remote_dir = os.path.dirname(target_path)
        if remote_dir:
            await loop.run_in_executor(
                None, lambda: ssh.execute(
                    f"mkdir -p {shlex.quote(remote_dir)}", timeout=10))

        try:
            await loop.run_in_executor(
                None, lambda: ssh.upload_file(
                    local_path, target_path, recursive=is_dir, timeout=300))
        except RuntimeError as e:
            raise HTTPException(status_code=400, detail=f"推送失败: {e}")
    finally:
        ssh.disconnect()

    kind = "目录" if is_dir else "文件"
    return {"message": f"{kind}已推送到板端: {target_path}", "remote_path": target_path}


@router.post("/files/copy-to-so")
async def copy_to_so_path(request: Request, payload: CopyToSoRequest):
    """在板端将推送的文件从中转目录复制到运行 so 路径。"""
    import asyncio
    session = request.state.session
    ssh_config = session.ssh_config

    if not ssh_config or not ssh_config.host:
        raise HTTPException(status_code=400, detail="请先配置 SSH 连接")
    if not payload.source_path or not payload.so_path:
        raise HTTPException(status_code=400, detail="请填写源路径和运行 so 路径")

    from app.core.ssh_manager import SSHManager
    ssh = SSHManager(ssh_config)
    loop = asyncio.get_event_loop()
    connected = await loop.run_in_executor(None, ssh.connect)
    if not connected:
        raise HTTPException(status_code=400, detail=f"SSH 连接失败: {ssh.last_error}")

    try:
        # 确保目标 so 路径存在
        source = payload.source_path.rstrip("/")
        so_path = payload.so_path.rstrip("/")

        if payload.board_type == "linux":
            import shlex
            password = getattr(ssh_config, 'target_password', '') or getattr(ssh_config, 'password', '')
            pwd_escaped = shlex.quote(password)
            mkdir_cmd = f"echo {pwd_escaped} | sudo -S mkdir -p {so_path}"
            cp_cmd = f"echo {pwd_escaped} | sudo -S cp -rf {source}/* {so_path}/ 2>/dev/null; echo {pwd_escaped} | sudo -S cp -rf {source}/*.so {so_path}/ 2>/dev/null"
        else:
            # QNX 无 sudo
            mkdir_cmd = f"mkdir -p {so_path}"
            cp_cmd = f"cp -rf {source}/* {so_path}/ 2>/dev/null; cp -rf {source}/*.so {so_path}/ 2>/dev/null"

        # 创建目标目录
        await loop.run_in_executor(None, lambda: ssh.execute(mkdir_cmd, timeout=10))

        # 复制文件
        exit_code, stdout, stderr = await loop.run_in_executor(
            None, lambda: ssh.execute(cp_cmd, timeout=30))

        if exit_code != 0 and "No such file" in (stderr or ""):
            raise HTTPException(status_code=400, detail=f"复制失败: {stderr}")

        # 验证复制结果
        ls_cmd = f"ls {so_path}/*.so 2>/dev/null | wc -l"
        _, count_out, _ = await loop.run_in_executor(None, lambda: ssh.execute(ls_cmd, timeout=5))
        file_count = count_out.strip()

        return {
            "message": f"已复制到运行路径 {so_path}/ ({file_count} 个 so 文件)",
            "board_type": payload.board_type,
        }
    finally:
        ssh.disconnect()


# -------------------------------------------------------------------------
# 目录扫描 + 批量推送（按树选择文件，逐文件配置板端目标路径）
# -------------------------------------------------------------------------

class ScanTreeRequest(BaseModel):
    """扫描 PC 本地目录，返回按后缀过滤后的文件树。"""
    root_path: str
    extensions: List[str] = [".so"]
    max_files: int = 5000


class PushTreeItem(BaseModel):
    """单个待推送文件及其板端目标路径。"""
    local_path: str
    remote_path: str
    use_sudo: bool = False


class PushTreeRequest(BaseModel):
    """批量推送请求。"""
    items: List[PushTreeItem] = []
    board_type: str = "linux"  # "linux" or "qnx"
    tmp_dir: str = "/tmp"      # Linux 下 sudo 上传的中转目录


# 扫描时跳过的重型/版本控制目录，避免把无关文件树带进来
_SCAN_SKIP_DIRS = {
    ".git", ".svn", ".hg", "node_modules", "__pycache__", ".pytest_cache",
    ".cache", ".idea", ".vscode",
}


def _normalize_scan_extensions(values: List[str]) -> set:
    """把用户输入的后缀统一成小写、带点形式；为空时默认 .so。"""
    result = set()
    for raw in values or []:
        text = (raw or "").strip().lower().lstrip("*")
        if not text:
            continue
        if not text.startswith("."):
            text = "." + text
        result.add(text)
    return result or {".so"}


def _scan_dir_node(dir_path: str, rel: str, exts: set, inventory: set,
                   matched: list, max_files: int, state: dict):
    """递归扫描目录；只保留包含匹配文件的目录节点（无匹配返回 None）。"""
    try:
        entries = sorted(
            os.scandir(dir_path),
            key=lambda item: (not item.is_dir(follow_symlinks=False), item.name.lower()),
        )
    except OSError:
        return None

    children = []
    for entry in entries:
        name = entry.name
        if entry.is_dir(follow_symlinks=False):
            if name in _SCAN_SKIP_DIRS:
                continue
            child_rel = f"{rel}/{name}" if rel else name
            child = _scan_dir_node(
                entry.path, child_rel, exts, inventory, matched, max_files, state)
            if child is not None:
                children.append(child)
            continue

        if not entry.is_file(follow_symlinks=False):
            continue

        ext = os.path.splitext(name)[1].lower()
        if ext:
            inventory.add(ext)
        if ext not in exts:
            continue
        if len(matched) >= max_files:
            state["truncated"] = True
            continue

        try:
            size = entry.stat().st_size
        except OSError:
            size = 0
        matched.append(entry.path)
        children.append({
            "name": name,
            "path": entry.path,
            "rel": f"{rel}/{name}" if rel else name,
            "is_dir": False,
            "size": size,
            "ext": ext,
        })

    if not children:
        return None
    return {
        "name": os.path.basename(dir_path),
        "path": dir_path,
        "rel": rel,
        "is_dir": True,
        "children": children,
    }


@router.post("/files/scan-tree")
async def scan_local_tree(payload: ScanTreeRequest):
    """扫描 PC 本地路径，按后缀白名单返回文件树。

    同时返回扫描到的全部后缀清单，前端据此提供可选后缀。
    """
    root_text = (payload.root_path or "").strip()
    if not root_text:
        raise HTTPException(status_code=400, detail="请提供要扫描的本地路径")

    root_path = os.path.abspath(os.path.expanduser(root_text))
    if not os.path.exists(root_path):
        raise HTTPException(status_code=400, detail=f"路径不存在: {root_text}")

    exts = _normalize_scan_extensions(payload.extensions)
    try:
        max_files = max(1, min(int(payload.max_files or 5000), 20000))
    except (TypeError, ValueError):
        max_files = 5000

    inventory: set = set()
    matched: list = []
    state = {"truncated": False}

    if os.path.isdir(root_path):
        tree = _scan_dir_node(root_path, "", exts, inventory, matched, max_files, state)
        if tree is None:
            tree = {
                "name": os.path.basename(root_path) or root_path,
                "path": root_path,
                "rel": "",
                "is_dir": True,
                "children": [],
            }
    else:
        # 允许直接指定单个文件
        ext = os.path.splitext(root_path)[1].lower()
        if ext:
            inventory.add(ext)
        if ext in exts:
            matched.append(root_path)
        try:
            size = os.path.getsize(root_path)
        except OSError:
            size = 0
        tree = {
            "name": os.path.basename(root_path),
            "path": root_path,
            "rel": os.path.basename(root_path),
            "is_dir": False,
            "size": size,
            "ext": ext,
        }

    return {
        "root_path": root_path,
        "extensions": sorted(inventory),
        "tree": tree,
        "matched_count": len(matched),
        "truncated": state["truncated"],
    }


async def _scp_single_file(ssh, ssh_config, local_path: str, remote_path: str,
                           timeout: int = 300) -> None:
    """上传单个文件到板端（优先复用已建立的 SFTP，跳板机模式不依赖 sshpass）。"""
    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(
            None, lambda: ssh.upload_file(local_path, remote_path, timeout=timeout))
    except RuntimeError as e:
        raise RuntimeError(str(e))


def _push_failure_hint(message: str, use_sudo: bool, board_type: str) -> str:
    """为常见推送失败补充操作提示。"""
    text = (message or "").strip()
    lowered = text.lower()
    if (
        "permission denied" in lowered
        and not use_sudo
        and board_type == "linux"
        and "sudo 中转" not in text
    ):
        text += "；目标目录无写权限，可勾选「sudo 中转」后重试"
    if use_sudo and ("password is required" in lowered or "no password was provided" in lowered):
        text += "；请在 SSH 配置中填写板端 sudo 密码"
    return text


@router.post("/files/push-tree")
async def push_tree_to_board(request: Request, payload: PushTreeRequest):
    """批量推送文件到板端，每个文件使用各自的目标路径。

    Linux 下勾选 ``use_sudo`` 的文件先 SCP 到板端 tmp 中转目录，
    再用 ``sudo`` 复制到最终路径（板端目录无写权限时使用）。
    """
    import shlex
    import posixpath

    session = request.state.session
    ssh_config = session.ssh_config

    if not ssh_config or not ssh_config.host:
        raise HTTPException(status_code=400, detail="请先配置 SSH 连接")

    items = payload.items or []
    if not items:
        raise HTTPException(status_code=400, detail="请先选择要推送的文件")

    board_type = (payload.board_type or "linux").strip().lower()
    tmp_dir = (payload.tmp_dir or "/tmp").strip() or "/tmp"
    sudo_password = (
        getattr(ssh_config, "target_password", "") or getattr(ssh_config, "password", "")
    )

    from app.core.ssh_manager import SSHManager
    ssh = SSHManager(ssh_config)
    loop = asyncio.get_event_loop()
    connected = await loop.run_in_executor(None, ssh.connect)
    if not connected:
        raise HTTPException(status_code=400, detail=f"SSH 连接失败: {ssh.last_error}")

    results = []
    try:
        for item in items:
            local_raw = (item.local_path or "").strip()
            remote_raw = (item.remote_path or "").strip()
            use_sudo = bool(item.use_sudo) and board_type == "linux"
            try:
                if not local_raw:
                    raise RuntimeError("本地路径为空")
                if not remote_raw:
                    raise RuntimeError("未配置板端目标路径")
                local_path = os.path.abspath(os.path.expanduser(local_raw))
                if not os.path.isfile(local_path):
                    raise RuntimeError(f"本地文件不存在: {local_raw}")

                filename = os.path.basename(local_path)
                # 以 / 结尾视为目标目录，否则视为完整文件路径
                if remote_raw.endswith("/"):
                    target_path = posixpath.join(remote_raw, filename)
                else:
                    target_path = remote_raw
                target_dir = posixpath.dirname(target_path) or "/"

                if use_sudo:
                    tmp_root = posixpath.join(tmp_dir, f"push_{uuid4().hex[:12]}")
                    tmp_file = posixpath.join(tmp_root, filename)
                    made_tmp = False
                    try:
                        mk = ssh.execute(f"mkdir -p {shlex.quote(tmp_root)}", timeout=10)
                        if mk[0] != 0:
                            raise RuntimeError(
                                f"创建板端中转目录失败: {mk[2].strip() or mk[1].strip()}")
                        made_tmp = True
                        await _scp_single_file(ssh, ssh_config, local_path, tmp_file)

                        sudo_prefix = (
                            f"echo {shlex.quote(sudo_password)} | sudo -S "
                            if sudo_password else "sudo -n "
                        )
                        mkdir_res = ssh.execute(
                            f"{sudo_prefix}mkdir -p {shlex.quote(target_dir)}",
                            timeout=15)
                        if mkdir_res[0] != 0:
                            raise RuntimeError(
                                f"sudo 创建目标目录失败: "
                                f"{mkdir_res[2].strip() or mkdir_res[1].strip()}")
                        cp_res = ssh.execute(
                            f"{sudo_prefix}cp -p -f "
                            f"{shlex.quote(tmp_file)} {shlex.quote(target_path)}",
                            timeout=60)
                        if cp_res[0] != 0:
                            raise RuntimeError(
                                f"sudo 复制到目标路径失败: "
                                f"{cp_res[2].strip() or cp_res[1].strip()}")
                    finally:
                        if made_tmp:
                            try:
                                ssh.execute(
                                    f"rm -f {shlex.quote(tmp_file)}; "
                                    f"rmdir {shlex.quote(tmp_root)} 2>/dev/null",
                                    timeout=10)
                            except Exception:
                                pass
                else:
                    if target_dir and target_dir != "/":
                        mk = ssh.execute(
                            f"mkdir -p {shlex.quote(target_dir)}", timeout=10)
                        if mk[0] != 0:
                            raise RuntimeError(
                                f"创建板端目录失败: {mk[2].strip() or mk[1].strip()}")
                    await _scp_single_file(ssh, ssh_config, local_path, target_path)

                results.append({
                    "local_path": local_path,
                    "remote_path": target_path,
                    "ok": True,
                    "message": f"已推送到 {target_path}",
                })
            except Exception as e:
                results.append({
                    "local_path": item.local_path,
                    "remote_path": item.remote_path,
                    "ok": False,
                    "message": _push_failure_hint(str(e), use_sudo, board_type),
                })
    finally:
        ssh.disconnect()

    success_count = sum(1 for item in results if item["ok"])
    fail_count = len(results) - success_count
    if fail_count == 0:
        message = f"已推送 {success_count} 个文件到板端"
    elif success_count == 0:
        message = f"推送失败（{fail_count} 个文件）"
    else:
        message = f"成功 {success_count} 个，失败 {fail_count} 个"

    return {
        "message": message,
        "success_count": success_count,
        "fail_count": fail_count,
        "results": results,
    }


# =========================================================================
# AI 功能接口
# =========================================================================


class AnalyzeRequest(BaseModel):
    """AI 失败分析请求。"""
    case_id: str
    force: bool = False  # 兼容旧前端字段；AI 分析本就不缓存，每次都会重新调用


class ReportRequest(BaseModel):
    """AI 报告生成请求。"""
    format: str = "markdown"  # markdown / text / json


def _get_ai_service(session):
    """获取 session 的 AIService 实例（延迟创建）。"""
    from app.ai.service import AIService

    if not hasattr(session, '_ai_service') or session._ai_service is None:
        ai_config = _global_config_store.load(
            "ai_config", AIConfig, AIConfig()
        )
        session._ai_service = AIService(ai_config.model_dump())
    return session._ai_service


_WRITEBACK_CONTENT_FIELDS = (
    'test_type', 'requirement_id', 'design_method', 'description',
    'prerequisites', 'test_steps', 'expected_result', 'priority',
)


def _sync_session_case_content(session, items) -> int:
    """把前端提交的用例定义字段同步到 ``session.test_cases``。

    返回匹配并同步的用例数。仅处理定义字段，不触碰执行状态 / 实际结果 /
    BUG 判定 / 日志 / 测试人员与日期。
    """
    from app.core.excel_handler import ExcelHandler

    matched_count = 0
    for item in items:
        key = (item.case_key or "").strip()
        cid = (item.case_id or "").strip()
        target = None
        for case in session.test_cases:
            case_key = case.get("case_key") or (
                f"{case.get('source_sheet', '')}:{case.get('row_number', 0)}:"
                f"{case.get('case_id', '')}"
            )
            if (key and case_key == key) or (
                not key and cid and case.get("case_id") == cid
            ):
                target = case
                break
        if target is None:
            continue

        for field in _WRITEBACK_CONTENT_FIELDS:
            value = getattr(item, field, None)
            if value is None:
                continue
            target[field] = value
            if field == 'expected_result':
                target["expected_keywords"] = (
                    ExcelHandler._parse_expected_keywords(value)
                )
        matched_count += 1
    return matched_count


def _get_cases_as_objects(session) -> list:
    """将 session.test_cases (list of dict) 转换为 TestCase 对象列表。"""
    return [TestCase(**c) for c in session.test_cases]


def _mask_api_key(key: str) -> str:
    """API Key 掩码，不向前端返回完整密钥。"""
    if key and len(key) > 8:
        return key[:4] + "****" + key[-4:]
    return "****" if key else ""


def _profile_summary(entry: AIProfileEntry) -> dict:
    """配置方案摘要（用于列表展示，隐藏完整 API Key）。"""
    return {
        "id": entry.id,
        "name": entry.name,
        "ai_enabled": entry.config.ai_enabled,
        "ai_protocol": entry.config.ai_protocol,
        "ai_model": entry.config.ai_model,
        "ai_base_url": entry.config.ai_base_url,
        "ai_api_key_masked": _mask_api_key(entry.config.ai_api_key),
        "created_at": entry.created_at,
        "updated_at": entry.updated_at,
    }


class AIProfileCreateRequest(BaseModel):
    """新建 AI 配置方案请求；config 为空时取当前已生效的 AI 配置。"""
    name: str
    config: Optional[AIConfig] = None


class AISystemPromptsUpdateRequest(BaseModel):
    """仅更新系统提示词，避免覆盖同一方案中其他 AI 配置。"""
    prompts: Dict[str, str] = Field(default_factory=dict)


@router.get("/ai/config")
async def get_ai_config(request: Request):
    """获取 AI 配置（全局共享，不跟 session 绑定）。"""
    config = _global_config_store.load(
        "ai_config", AIConfig, AIConfig()
    )
    # 不返回完整 API Key，只返回掩码
    data = config.model_dump()
    data["ai_api_key_masked"] = _mask_api_key(config.ai_api_key)
    data.pop("ai_api_key", None)
    return data


@router.get("/ai/prompts")
async def list_ai_prompts():
    """列出所有 AI 功能的系统提示词元数据及内置默认值。

    当前用户自定义值随 ``GET /ai/config`` 的 ``ai_system_prompts`` 返回。
    """
    from app.ai.prompts.registry import AI_PROMPT_FEATURES

    return {"prompts": [feature.to_dict() for feature in AI_PROMPT_FEATURES]}


@router.put("/ai/prompts")
async def set_ai_prompts(
    request: Request, payload: AISystemPromptsUpdateRequest
):
    """保存系统提示词配置。

    只更新 ``ai_system_prompts``，保留当前方案中的协议、模型、密钥等设置；
    提示词归属于当前激活的 AI 配置方案。
    """
    session = request.state.session
    if _ai_profile_store.get_active() is None:
        raise HTTPException(status_code=400, detail="请先新增一套配置方案后再编辑")

    old = _global_config_store.load("ai_config", AIConfig, AIConfig())
    # 通过 AIConfig 重新校验，自动清理空白提示词
    config = AIConfig(**{
        **old.model_dump(),
        "ai_system_prompts": payload.prompts,
    })
    _global_config_store.save("ai_config", config)
    _ai_profile_store.update_active(config)
    if hasattr(session, "_ai_service"):
        session._ai_service = None
    return {
        "message": "提示词配置已保存",
        "ai_system_prompts": config.ai_system_prompts,
    }


@router.post("/ai/config")
async def set_ai_config(request: Request, config: AIConfig):
    """保存 AI 配置（全局共享）。

    配置必须归属于某个方案：没有激活方案时拒绝保存，避免产生无法编辑的
    游离配置。
    """
    session = request.state.session
    if _ai_profile_store.get_active() is None:
        raise HTTPException(status_code=400, detail="请先新增一套配置方案后再编辑")
    # 如果前端发来空 key 但之前有 key，保留旧 key
    if not config.ai_api_key:
        old = _global_config_store.load(
            "ai_config", AIConfig, AIConfig()
        )
        if old.ai_api_key:
            config.ai_api_key = old.ai_api_key
    _global_config_store.save("ai_config", config)
    # 若当前选中了配置方案，同步更新该方案的快照
    _ai_profile_store.update_active(config)
    # 重置 AIService 使新配置生效
    if hasattr(session, '_ai_service'):
        session._ai_service = None
    return {"message": "AI 配置已保存"}


@router.get("/ai/profiles")
async def list_ai_profiles():
    """列出所有 AI 配置方案及当前激活方案。"""
    bundle = _ai_profile_store.load_bundle()
    return {
        "profiles": [_profile_summary(p) for p in bundle.profiles],
        "active_id": bundle.active_id,
    }


@router.post("/ai/profiles")
async def create_ai_profile(payload: AIProfileCreateRequest, request: Request):
    """把配置另存为一个新方案并设为激活方案。

    前端会传入未保存的表单配置，此时不会覆盖原激活方案的快照。
    空 API Key 沿用当前生效配置中的密钥（表单不回显完整密钥）。
    """
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="配置方案名称不能为空")
    config = payload.config or _global_config_store.load("ai_config", AIConfig, AIConfig())
    if not config.ai_api_key:
        old = _global_config_store.load("ai_config", AIConfig, AIConfig())
        if old.ai_api_key:
            config.ai_api_key = old.ai_api_key
    try:
        entry = _ai_profile_store.create(name, config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # 新方案即当前表单内容，同步设为生效配置
    _global_config_store.save("ai_config", config)
    session = request.state.session
    if hasattr(session, '_ai_service'):
        session._ai_service = None
    return {"message": f"配置方案「{entry.name}」已保存", "profile": _profile_summary(entry)}


@router.post("/ai/profiles/{profile_id}/activate")
async def activate_ai_profile(profile_id: str, request: Request):
    """切换到指定配置方案：把方案快照写回当前生效配置。"""
    try:
        entry = _ai_profile_store.activate(profile_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="配置方案不存在")
    _global_config_store.save("ai_config", entry.config)
    session = request.state.session
    if hasattr(session, '_ai_service'):
        session._ai_service = None
    return {"message": f"已切换到配置方案「{entry.name}」", "profile": _profile_summary(entry)}


@router.delete("/ai/profiles/{profile_id}")
async def delete_ai_profile(profile_id: str, request: Request):
    """删除指定配置方案。

    删除激活方案时自动激活剩余的第一个方案；没有剩余方案则当前生效配置
    保持不变，但前端将禁止继续编辑，直到新增方案。
    """
    try:
        switched, new_active = _ai_profile_store.delete(profile_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="配置方案不存在")

    if switched and new_active is not None:
        _global_config_store.save("ai_config", new_active.config)
        session = request.state.session
        if hasattr(session, '_ai_service'):
            session._ai_service = None

    return {
        "message": "配置方案已删除",
        "active_id": new_active.id if new_active else None,
    }


@router.get("/cleanup/config")
async def get_cleanup_config(request: Request):
    """获取上传文件清理配置（全局共享）。"""
    config = _global_config_store.load(
        "cleanup_config", CleanupConfig, CleanupConfig()
    )
    return config.model_dump()


@router.post("/cleanup/config")
async def set_cleanup_config(request: Request, config: CleanupConfig):
    """保存上传文件清理配置（全局共享）。"""
    if config.retention_days < 1:
        raise HTTPException(status_code=400, detail="保留天数不能小于 1")
    if config.check_interval_hours < 1:
        raise HTTPException(status_code=400, detail="检查间隔不能小于 1 小时")
    _global_config_store.save("cleanup_config", config)
    return {"message": "清理配置已保存"}


@router.post("/cleanup/run")
async def run_cleanup_now(request: Request):
    """立即执行一次上传文件清理。"""
    from app.core.file_cleanup import cleanup_old_uploads
    config = _global_config_store.load(
        "cleanup_config", CleanupConfig, CleanupConfig()
    )
    removed = cleanup_old_uploads(config.retention_days)
    return {"message": f"清理完成，删除了 {removed} 个过期文件/目录", "removed": removed}


@router.get("/cleanup/stats")
async def get_cleanup_stats(request: Request):
    """获取上传文件存储统计信息。"""
    from app.core.file_cleanup import get_uploads_stats
    stats = get_uploads_stats()
    config = _global_config_store.load(
        "cleanup_config", CleanupConfig, CleanupConfig()
    )
    return {**stats, "config": config.model_dump()}


class AIModelsRequest(BaseModel):
    """查询模型列表请求；字段为空时回退到当前生效的 AI 配置。"""
    ai_protocol: Optional[str] = None
    ai_base_url: Optional[str] = None
    ai_api_key: Optional[str] = None


@router.post("/ai/models")
async def list_ai_models(payload: AIModelsRequest):
    """按接入地址查询可用模型列表。

    查询失败（地址不可达、端点不支持、鉴权失败）返回空列表，
    前端保留手动输入，不视为错误。
    """
    from app.ai.model_listing import list_models

    saved = _global_config_store.load("ai_config", AIConfig, AIConfig())
    protocol = payload.ai_protocol or saved.ai_protocol
    base_url = payload.ai_base_url if payload.ai_base_url is not None else saved.ai_base_url
    api_key = payload.ai_api_key or saved.ai_api_key
    models = await list_models(protocol, base_url, api_key)
    return {"models": models}


@router.post("/ai/test")
async def test_ai_connection(request: Request):
    """测试 AI Provider 连通性。"""
    session = request.state.session
    service = _get_ai_service(session)
    result = await service.test_connection()
    return result


@router.post("/ai/analyze")
async def analyze_failure(request: Request, payload: AnalyzeRequest):
    """AI 失败分析：分析指定用例的失败根因。"""
    session = request.state.session
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用，请先配置 AI 设置")

    # 查找用例
    case = None
    for c in _get_cases_as_objects(session):
        case_key = c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}"
        if case_key == payload.case_id or c.case_id == payload.case_id:
            case = c
            break

    if case is None:
        raise HTTPException(status_code=404, detail=f"用例 {payload.case_id} 不存在")

    if case.status.upper() not in ("FAIL", "REVIEW"):
        raise HTTPException(
            status_code=400,
            detail=f"用例 {case.case_id} 状态为 {case.status}，只有 Fail/Review 可分析"
        )

    result = await service.analyze_failure(
        case_id=case.case_id,
        description=case.description,
        test_steps=case.test_steps,
        expected_result=case.expected_result,
        actual_output=case.actual_result,
        match_reason=case.remarks,
        error_msg="",
        force_refresh=payload.force,
    )

    if not result or result.get("_error"):
        detail = (result or {}).get("_error") or "AI 分析失败，请检查 AI 配置和网络连接"
        raise HTTPException(status_code=502, detail=detail)

    return {"analysis": result}


@router.post("/ai/analyze/stream")
async def analyze_failure_stream(request: Request, payload: AnalyzeRequest):
    """AI 失败分析（SSE 流式输出）。

    事件格式（每行一个 JSON）:
    - {"type": "delta", "text": "..."}
    - {"type": "done", "analysis": {...}}
    - {"type": "error", "message": "..."}
    """
    session = request.state.session
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用，请先配置 AI 设置")

    # 查找用例
    case = None
    for c in _get_cases_as_objects(session):
        case_key = c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}"
        if case_key == payload.case_id or c.case_id == payload.case_id:
            case = c
            break

    if case is None:
        raise HTTPException(status_code=404, detail=f"用例 {payload.case_id} 不存在")

    if case.status.upper() not in ("FAIL", "REVIEW"):
        raise HTTPException(
            status_code=400,
            detail=f"用例 {case.case_id} 状态为 {case.status}，只有 Fail/Review 可分析"
        )

    async def event_stream():
        try:
            async for event in service.stream_analyze_failure(
                case_id=case.case_id,
                description=case.description,
                test_steps=case.test_steps,
                expected_result=case.expected_result,
                actual_output=case.actual_result,
                match_reason=case.remarks,
                error_msg="",
                force_refresh=payload.force,
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            message = f"流式分析异常: {type(e).__name__}: {e}"
            yield f"data: {json.dumps({'type': 'error', 'message': message}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/ai/analyze-all")
async def analyze_all_failures(request: Request):
    """AI 批量失败分析：分析所有 Fail 用例。"""
    session = request.state.session
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用")

    fail_cases = [c for c in _get_cases_as_objects(session) if c.status.upper() in ("FAIL", "REVIEW")]
    if not fail_cases:
        return {"analyses": [], "message": "没有需要分析的失败用例"}

    analyses = []
    errors = []
    for case in fail_cases:
        result = await service.analyze_failure(
            case_id=case.case_id,
            description=case.description,
            test_steps=case.test_steps,
            expected_result=case.expected_result,
            actual_output=case.actual_result,
            match_reason=case.remarks,
        )
        if not result:
            errors.append({"case_id": case.case_id, "error": "AI 分析失败"})
        elif result.get("_error"):
            errors.append({"case_id": case.case_id, "error": result["_error"]})
        else:
            analyses.append(result)

    return {
        "analyses": analyses,
        "errors": errors,
        "total": len(fail_cases),
        "analyzed": len(analyses),
    }


@router.post("/ai/report")
async def generate_report(request: Request, payload: ReportRequest):
    """AI 报告生成：基于当前执行结果生成测试报告。"""
    session = request.state.session
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用")

    cases = _get_cases_as_objects(session)
    if not cases:
        raise HTTPException(status_code=400, detail="没有用例数据，请先上传 Excel")

    # 汇总执行结果
    from datetime import date
    total = len(cases)
    pass_count = sum(1 for c in cases if c.status.upper() == "PASS")
    fail_count = sum(1 for c in cases if c.status.upper() == "FAIL")
    na_count = sum(1 for c in cases if c.status.upper() == "NA")
    skip_count = total - pass_count - fail_count - na_count

    execution_summary = {
        "total": total,
        "pass": pass_count,
        "fail": fail_count,
        "na": na_count,
        "skip": skip_count,
        "duration_seconds": 0,
        "date": date.today().isoformat(),
        "sheet": cases[0].source_sheet if cases else "",
    }

    results = []
    for c in cases:
        results.append({
            "case_id": c.case_id,
            "description": c.description,
            "status": c.status,
            "match_reason": c.remarks,
            "error_msg": "",
        })

    report = await service.generate_report(
        execution_summary=execution_summary,
        results=results,
        format=payload.format,
    )

    if report is None:
        raise HTTPException(status_code=502, detail="AI 报告生成失败")

    return report


@router.post("/ai/judge")
async def ai_judge_result(request: Request, payload: AnalyzeRequest):
    """AI 结果判定：对指定用例进行 AI 语义判定。"""
    session = request.state.session
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用")

    case = None
    for c in _get_cases_as_objects(session):
        case_key = c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}"
        if case_key == payload.case_id or c.case_id == payload.case_id:
            case = c
            break

    if case is None:
        raise HTTPException(status_code=404, detail=f"用例 {payload.case_id} 不存在")

    case_key = case.case_key or f"{case.source_sheet}:{case.row_number}:{case.case_id}"
    # 优先使用执行时保存的完整输出；没有（如历史导入）时退回实际结果摘要
    actual_output = (getattr(session, "case_outputs", {}) or {}).get(case_key) \
        or case.actual_result

    # 工作区配置以 KB 为单位，判定接口按字符截取（1 KB ≈ 1024 字符）
    max_log_kb = int(
        getattr(session.workspace, "judge_log_max_kb", 0) or 0)
    max_log_chars = max_log_kb * 1024 if max_log_kb > 0 else 0

    result = await service.judge_result(
        expected_text=case.expected_result,
        actual_output=actual_output,
        case_description=case.description,
        test_steps=case.test_steps,
        max_actual_output_chars=max_log_chars,
    )

    if result is None:
        raise HTTPException(status_code=502, detail="AI 判定失败")
    ai_error = result.get("_error")
    if ai_error:
        raise HTTPException(status_code=502, detail=f"AI 判定失败：{ai_error}")

    ai_status = str(result.get("status", "") or "")
    # 仅明确的 Pass/Fail 更新状态；NEED_REVIEW 及其他异常统一转人工确认
    new_status = ai_status if ai_status in ("Pass", "Fail") else "Review"
    ai_confidence = float(result.get("confidence", 0.0) or 0.0)
    ai_reason = result.get("reason", "") or ""
    ai_evidence = result.get("evidence") or []

    from app.core.remarks import build_judgment_from_case, build_remark_from_case

    # 写回内存用例字段，页面与后续下载立即可见
    case.status = new_status
    case.ai_judged = True
    case.ai_status = ai_status
    case.ai_confidence = ai_confidence
    case.ai_reason = ai_reason
    case.ai_evidence = ai_evidence
    case.judgment = build_judgment_from_case(case)
    case.remarks = build_remark_from_case(case)

    # 实际结果摘要保持与执行时一致的格式
    from app.core.test_case import TestResult
    from app.core.executor_adapter import ExecutorAdapter

    summary_result = TestResult(
        case_id=case.case_id,
        status=new_status,
        ai_judged=True,
        ai_status=ai_status,
        ai_confidence=ai_confidence,
        ai_reason=ai_reason,
        ai_evidence=ai_evidence,
    )
    passed = None if new_status == "Review" else new_status == "Pass"
    case.actual_result = ExecutorAdapter._build_evidence_summary(
        summary_result, passed)

    case_patch = {
        "status": case.status,
        "ai_judged": case.ai_judged,
        "ai_status": case.ai_status,
        "ai_confidence": case.ai_confidence,
        "ai_reason": case.ai_reason,
        "ai_evidence": case.ai_evidence,
        "actual_result": case.actual_result,
        "judgment": case.judgment,
        "remarks": case.remarks,
    }
    # 保留日志路径：前端据此继续读取板端日志；为空时不要覆盖已有值
    if case.log_file:
        case_patch["log_file"] = case.log_file

    # 同步回 session.test_cases，供 GET /cases 与后续操作读取
    for state_case in getattr(session, "test_cases", []) or []:
        if not isinstance(state_case, dict):
            continue
        state_key = state_case.get("case_key") or (
            f"{state_case.get('source_sheet', '')}:"
            f"{state_case.get('row_number', '')}:{state_case.get('case_id', '')}"
        )
        if state_key == case_key:
            state_case.update(case_patch)
            break

    # 写回结果 Excel（失败不影响接口返回）
    excel_updated = False
    if session.excel_path and os.path.exists(session.excel_path):
        try:
            from app.core.excel_handler import ExcelHandler
            handler = ExcelHandler()
            handler.load(session.excel_path)
            handler.save_results([case], session.excel_path)
            excel_updated = True
        except Exception:
            excel_updated = False

    return {
        "judgment": result,
        "case_patch": case_patch,
        "excel_updated": excel_updated,
    }


class ParseStepsRequest(BaseModel):
    """AI 步骤解析请求（单条）。"""
    step_text: str
    context: str = ""
    case_id: str = ""
    # True = 跳过规则解析，强制真实调用 AI（步骤表格中的「AI 解析」按钮）
    force_ai: bool = False


class ParseStepsBatchRequest(BaseModel):
    """AI 步骤批量解析请求。"""
    case_ids: list[str] = []  # 空 = 解析全部


class RewriteStepsRequest(BaseModel):
    """AI 步骤重写请求（单条）。"""
    step_text: str
    context: str = ""
    case_id: str = ""
    # 兼容旧前端字段；AI 重写本就不缓存，每次都会重新调用
    force_ai: bool = False


def _validate_step_text(step_text: str) -> dict:
    """用规则解析器检查步骤文本的识别情况（不执行任何命令）。"""
    try:
        csteps: list[CommandStep] = CommandParser.parse(step_text or "")
    except Exception as exc:
        return {
            "total_steps": 0,
            "executable_steps": 0,
            "unrecognized_steps": [f"解析失败：{exc}"],
        }

    executable_kinds = {"command", "cd", "nvsipl_input", "enter_dir"}
    executable = sum(1 for s in csteps if s.kind in executable_kinds)
    unrecognized = [
        s.description or ""
        for s in csteps
        if s.kind == "skip" and "未识别步骤" in (s.description or "")
    ]
    return {
        "total_steps": len(csteps),
        "executable_steps": executable,
        "unrecognized_steps": unrecognized[:20],
    }


@router.post("/ai/rewrite-steps")
async def ai_rewrite_steps(request: Request, payload: RewriteStepsRequest):
    """AI 重写测试步骤：改写为程序可识别的规范写法，供前端 diff 后人工确认。"""
    session = request.state.session
    if session.is_running:
        raise HTTPException(status_code=400, detail="测试执行中，不进行步骤重写")
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用，请先配置 AI 设置")

    result = await service.rewrite_steps(
        step_text=payload.step_text,
        context=payload.context,
        force_refresh=payload.force_ai,
    )

    if result is None:
        raise HTTPException(status_code=502, detail="AI 步骤重写失败")
    if "_error" in result and not result.get("rewritten_steps"):
        raise HTTPException(status_code=502, detail=result["_error"])

    rewritten = result.get("rewritten_steps", "")
    result["validation"] = _validate_step_text(rewritten)
    result["original_validation"] = _validate_step_text(payload.step_text)
    return result


@router.post("/ai/parse-steps")
async def ai_parse_steps(request: Request, payload: ParseStepsRequest):
    """AI 步骤解析：将测试步骤描述解析为可执行命令序列。"""
    session = request.state.session
    if session.is_running:
        raise HTTPException(status_code=400, detail="测试执行中，不进行步骤解析")
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用，请先配置 AI 设置")

    def _cache_parsed_steps(parsed: dict):
        """把单条解析结果写入会话缓存，供命令预览复用。"""
        if not payload.case_id:
            return
        if not hasattr(session, 'ai_parsed_steps'):
            session.ai_parsed_steps = {}
        session.ai_parsed_steps[payload.case_id] = parsed.get("parsed_steps", [])

    # 规则先行：CommandParser 能解出足够可执行步骤则直接返回，不调 AI。
    # force_ai=True 时跳过规则解析，确保手动点击「AI 解析」真正调用大模型。
    if not payload.force_ai:
        rule_result = _rule_parse_steps(payload.step_text)
        if rule_result is not None:
            _cache_parsed_steps(rule_result)
            return rule_result

    result = await service.parse_steps(
        step_text=payload.step_text,
        context=payload.context,
        force_refresh=payload.force_ai,
    )

    if result is None:
        raise HTTPException(status_code=502, detail="AI 步骤解析失败")
    if "_error" in result and not result.get("parsed_steps"):
        raise HTTPException(status_code=502, detail=result["_error"])

    _cache_parsed_steps(result)
    return result


@router.post("/ai/parse-steps-batch")
async def ai_parse_steps_batch(request: Request, payload: ParseStepsBatchRequest):
    """AI 步骤批量解析：对所有（或指定）用例进行步骤解析。

    解析结果缓存到 session.ai_parsed_steps 供命令预览使用。
    """
    session = request.state.session
    if session.is_running:
        raise HTTPException(status_code=400, detail="测试执行中，不进行步骤解析")
    service = _get_ai_service(session)

    if not service.enabled:
        raise HTTPException(status_code=400, detail="AI 功能未启用")

    cases = _get_cases_as_objects(session)
    if not cases:
        raise HTTPException(status_code=400, detail="尚未上传用例")

    # 过滤指定用例
    if payload.case_ids:
        target_ids = set(payload.case_ids)
        cases = [c for c in cases if (
            (c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}") in target_ids
            or c.case_id in target_ids
        )]

    # 确保 session 有 ai_parsed_steps 字典
    if not hasattr(session, 'ai_parsed_steps'):
        session.ai_parsed_steps = {}

    results = {}
    success = 0
    failed = 0
    rule_hit = 0

    # 第一遍：规则先行，命中即采用；未命中按 test_steps 去重收集待 AI 解析项
    text_to_keys: dict[str, list[str]] = {}
    text_to_context: dict[str, str] = {}
    for case in cases:
        case_key = case.case_key or f"{case.source_sheet}:{case.row_number}:{case.case_id}"
        if not case.test_steps or not case.test_steps.strip():
            continue

        rule_result = _rule_parse_steps(case.test_steps)
        if rule_result is not None:
            results[case_key] = rule_result
            session.ai_parsed_steps[case_key] = rule_result["parsed_steps"]
            success += 1
            rule_hit += 1
            continue

        text_to_keys.setdefault(case.test_steps, []).append(case_key)
        text_to_context.setdefault(case.test_steps, case.description)

    # 第二遍：对剩余去重文本并发调 AI（限流 5）
    if text_to_keys:
        sem = asyncio.Semaphore(5)

        async def _parse_one(text: str, context: str) -> Optional[dict]:
            async with sem:
                return await service.parse_steps(step_text=text, context=context)

        unique_texts = list(text_to_keys.keys())
        tasks = [_parse_one(t, text_to_context[t]) for t in unique_texts]
        ai_results = await asyncio.gather(*tasks, return_exceptions=True)

        for text, res in zip(unique_texts, ai_results):
            for ck in text_to_keys[text]:
                if isinstance(res, Exception) or not res or "_error" in res:
                    failed += 1
                    continue
                results[ck] = res
                session.ai_parsed_steps[ck] = res.get("parsed_steps", [])
                success += 1

    return {
        "results": results,
        "total": len(cases),
        "success": success,
        "failed": failed,
        "rule_hit": rule_hit,
    }


# =========================================================================
# 执行历史记录 & 测试报告 API
# =========================================================================


@router.get("/runs")
async def list_runs(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    project_id: str = Query("", description="按项目外壳过滤；空 = 不过滤"),
    case_version: str = Query("", description="按所用用例版本过滤；空 = 不过滤"),
):
    """获取执行记录列表（全局，不限 session）。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    runs, total = await loop.run_in_executor(
        None, store.list_runs, limit, offset, project_id, case_version
    )
    return {"runs": runs, "total": total}


@router.get("/runs/compare")
async def compare_runs_endpoint(
    run1: str = Query(..., min_length=1),
    run2: str = Query(..., min_length=1),
):
    """对比两次执行记录。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    result = await loop.run_in_executor(None, store.compare_runs, run1, run2)
    if result is None:
        raise HTTPException(status_code=404, detail="未找到指定的执行记录")
    return result


@router.get("/runs/{run_id}")
async def get_run_detail(run_id: str):
    """获取单条执行记录详情（含全部用例结果）。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    run = await loop.run_in_executor(None, store.get_run, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="执行记录不存在")
    results = await loop.run_in_executor(None, store.get_run_results, run_id)
    return {"run": run, "results": results}


@router.delete("/runs/{run_id}")
async def delete_run_endpoint(run_id: str):
    """删除一条执行记录（级联删除用例结果）。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    found = await loop.run_in_executor(None, store.delete_run, run_id)
    if not found:
        raise HTTPException(status_code=404, detail="执行记录不存在")
    return {"message": "执行记录已删除"}


@router.post("/runs/batch-delete")
async def batch_delete_runs(run_ids: List[str]):
    """批量删除执行记录（级联删除用例结果）。"""
    from app.core.history_store import get_history_store

    if not run_ids:
        raise HTTPException(status_code=400, detail="请提供要删除的记录 ID")
    loop = asyncio.get_event_loop()
    store = get_history_store()
    deleted = await loop.run_in_executor(None, store.delete_runs_batch, run_ids)
    return {"message": f"成功删除 {deleted} 条记录", "deleted": deleted}


@router.get("/runs/{run_id}/download")
async def download_run_results(run_id: str):
    """下载执行记录对应的结果 Excel 文件。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    run = await loop.run_in_executor(None, store.get_run, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    excel_path = run.get("excel_path", "")
    if not excel_path:
        raise HTTPException(status_code=404, detail="该记录无关联的 Excel 文件")

    # excel_path 存储为相对路径（如 "uploads/<session_id>/file.xlsx"），
    # 相对于 backend/ 目录。用 __file__ 定位以避免 cwd 依赖。
    if os.path.isabs(excel_path):
        abs_path = excel_path
    else:
        _backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        abs_path = os.path.join(_backend_dir, excel_path)
    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="结果文件不存在（可能已被清理）")

    filename = run.get("excel_filename", "") or os.path.basename(abs_path)

    # 历史结果文件可能仍保留旧版「判断依据」表头，下载副本中统一改回「BUG」；
    # 不改动原始记录文件（执行历史应保持快照）。
    from app.core.excel_handler import ExcelHandler

    tmp_dir = None
    try:
        handler = ExcelHandler()
        handler.load(abs_path)
        if getattr(handler, "bug_header_renamed", False):
            tmp_dir = tempfile.mkdtemp(prefix="history_download_")
            abs_path = os.path.join(tmp_dir, filename)
            handler.workbook.save(abs_path)
    except Exception:
        # 解析失败时按原文件原样下载
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        tmp_dir = None

    from urllib.parse import quote
    encoded_filename = quote(filename)
    return FileResponse(
        abs_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"},
        background=BackgroundTask(shutil.rmtree, tmp_dir, True) if tmp_dir else None,
    )


@router.post("/reports/generate/{run_id}")
async def generate_run_report(
    request: Request,
    run_id: str,
    type: str = Query("summary", regex="^(summary|ai)$"),
):
    """为指定执行记录生成测试报告。

    type=summary: 使用本地报告生成器（无需 AI）
    type=ai: 调用 AI 生成报告（需已配置 AI）
    """
    from app.core.history_store import get_history_store
    from app.core.report_generator import ReportGenerator

    loop = asyncio.get_event_loop()
    store = get_history_store()
    run = await loop.run_in_executor(None, store.get_run, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="执行记录不存在")
    results = await loop.run_in_executor(None, store.get_run_results, run_id)

    report_id = uuid4().hex
    started = run.get("started_at", "")[:10]
    version = run.get("test_version", "")

    if type == "ai":
        session = request.state.session
        service = _get_ai_service(session)
        if not service.enabled:
            raise HTTPException(status_code=400, detail="AI 功能未启用")

        total = run.get("total_count", 0)
        pass_c = run.get("pass_count", 0)
        fail_c = run.get("fail_count", 0)
        from datetime import date
        exec_summary = {
            "total": total, "pass": pass_c, "fail": fail_c,
            "na": run.get("na_count", 0),
            "skip": total - pass_c - fail_c - run.get("na_count", 0),
            "duration_seconds": run.get("duration_seconds", 0),
            "date": started or date.today().isoformat(),
            "sheet": run.get("sheets_used", ""),
        }
        ai_results = [
            {"case_id": r["case_id"], "description": r.get("description", ""),
             "status": r["status"], "match_reason": r.get("match_reason", ""), "error_msg": ""}
            for r in results
        ]
        ai_report = await service.generate_report(
            execution_summary=exec_summary, results=ai_results, format="markdown")
        if ai_report is None:
            raise HTTPException(status_code=502, detail="AI 报告生成失败")

        content = ai_report.get("report", str(ai_report))
        title = f"AI 报告 — {version} — {started}"
        fmt = "markdown"
    else:
        generator = ReportGenerator()
        content = generator.generate_summary_report(run, results)
        title = f"测试报告 — {version} — {started}"
        fmt = "html"

    report_data = {
        "report_id": report_id,
        "run_id": run_id,
        "project_id": run.get("project_id", "") or "",
        "title": title,
        "report_type": type,
        "format": fmt,
        "content": content,
        "total_count": run.get("total_count", 0),
        "pass_count": run.get("pass_count", 0),
        "fail_count": run.get("fail_count", 0),
        "pass_rate": run.get("pass_rate", 0),
        "tester_name": run.get("tester_name", ""),
        "test_version": run.get("test_version", ""),
    }
    await loop.run_in_executor(None, store.save_report, report_data)
    return report_data


@router.post("/reports/generate-batch")
async def generate_batch_report(
    run_ids: List[str] = Body(..., description="选中的执行记录 ID 列表"),
):
    """为选中的多条执行记录生成一份合并摘要报告。

    同一用例（按 ``case_key`` 判定，回退 ``case_id``）若在多条记录中
    都出现，则采用开始时间较晚的那次执行结果，即「后一次结果覆盖
    前一次结果」。
    """
    from app.core.history_store import get_history_store
    from app.core.report_generator import ReportGenerator

    if not run_ids:
        raise HTTPException(status_code=400, detail="请选择至少一条执行记录")

    loop = asyncio.get_event_loop()
    store = get_history_store()

    loaded: List[tuple] = []
    for rid in run_ids:
        run = await loop.run_in_executor(None, store.get_run, rid)
        if not run:
            continue
        results = await loop.run_in_executor(None, store.get_run_results, rid)
        loaded.append((run, results))

    if not loaded:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    # 按开始时间升序，后执行的记录覆盖先执行的记录
    loaded.sort(key=lambda item: item[0].get("started_at") or "")

    merged: Dict[str, dict] = {}
    for _run, results in loaded:
        for result in results:
            key = result.get("case_key") or result.get("case_id") or ""
            if key:
                merged[key] = result

    merged_results = sorted(
        merged.values(),
        key=lambda r: (
            str(r.get("source_sheet") or ""),
            int(r.get("row_number") or 0),
        ),
    )

    def count(status: str) -> int:
        return sum(
            1 for r in merged_results
            if (r.get("status") or "").upper() == status
        )

    total = len(merged_results)
    pass_count = count("PASS")
    fail_count = count("FAIL")
    block_count = count("BLOCK")
    na_count = count("NA")
    nt_count = count("NT")
    review_count = count("REVIEW")
    pass_rate = round(pass_count / total * 100, 1) if total else 0

    def unique_run_values(key: str) -> List[str]:
        values: List[str] = []
        for run, _ in loaded:
            value = str(run.get(key) or "").strip()
            if value and value not in values:
                values.append(value)
        return values

    versions = unique_run_values("test_version")
    testers = unique_run_values("tester_name")
    excel_files = unique_run_values("excel_filename")

    sheets: List[str] = []
    for _run, results in loaded:
        for result in results:
            sheet = str(result.get("source_sheet") or "").strip()
            if sheet and sheet not in sheets:
                sheets.append(sheet)

    earliest_run = loaded[0][0]
    ended_values = [str(run.get("ended_at") or "") for run, _ in loaded]
    ended_at = max(ended_values) if any(ended_values) else None

    merged_run = {
        "run_id": ",".join(str(run.get("run_id") or "") for run, _ in loaded),
        "started_at": earliest_run.get("started_at") or datetime.now().isoformat(),
        "ended_at": ended_at,
        # 合并报告耗时取各次执行实际耗时之和
        "duration_seconds": sum(
            float(run.get("duration_seconds") or 0) for run, _ in loaded
        ),
        "test_version": " / ".join(versions),
        "tester_name": " / ".join(testers),
        "excel_filename": " / ".join(excel_files),
        "sheets_used": ", ".join(sheets),
        "total_count": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "block_count": block_count,
        "na_count": na_count,
        "nt_count": nt_count,
        "review_count": review_count,
        "pass_rate": pass_rate,
    }

    generator = ReportGenerator()
    content = generator.generate_summary_report(merged_run, merged_results)

    report_id = uuid4().hex
    started = str(merged_run["started_at"])[:10]
    title = (
        f"合并测试报告 — {' / '.join(versions) or '未知版本'} — {started}"
        f"（{len(loaded)} 次执行）"
    )
    # 所有选中记录同属一个项目时把合并报告落到该项目库；跨项目 / 无归属落全局库
    batch_project_ids = {
        str(run.get("project_id") or "").strip() for run, _ in loaded
    }
    batch_project_id = (
        next(iter(batch_project_ids))
        if len(batch_project_ids) == 1 and next(iter(batch_project_ids))
        else ""
    )
    report_data = {
        "report_id": report_id,
        # 合并报告不对应单条执行记录，run_id 留空（NULL，不触发外键校验）
        "run_id": None,
        "project_id": batch_project_id,
        "title": title,
        "report_type": "summary",
        "format": "html",
        "content": content,
        "total_count": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "pass_rate": pass_rate,
        "tester_name": " / ".join(testers),
        "test_version": " / ".join(versions),
    }
    await loop.run_in_executor(None, store.save_report, report_data)
    return report_data


@router.post("/reports/generate-summary")
async def generate_selected_cases_report(request: Request):
    """基于「测试执行」页面当前选中的用例生成摘要报告。

    与执行历史中的报告不同，本接口直接读取当前会话的用例快照
    （状态 / 实际结果等），不要求用例已经执行过；生成后同样写入
    报告库，便于在「记录报告 → 测试报告」中查看与导出。
    """
    from app.core.history_store import get_history_store
    from app.core.report_generator import ReportGenerator
    from app.core.remarks import build_remark_from_case

    session = request.state.session
    cases = [
        c for c in _get_cases_as_objects(session)
        if bool(getattr(c, "selected", False))
    ]
    if not cases:
        raise HTTPException(status_code=400, detail="请先选择至少一条测试用例")

    workspace = session.workspace
    task = session.current_task

    results = []
    for c in cases:
        results.append({
            "case_id": c.case_id,
            "case_key": c.case_key or f"{c.source_sheet}:{c.row_number}:{c.case_id}",
            "source_sheet": c.source_sheet,
            "description": c.description,
            "test_steps": c.test_steps,
            "expected_result": c.expected_result,
            "prerequisites": c.prerequisites,
            "priority": c.priority,
            "status": c.status or "NT",
            "actual_result": c.actual_result or "",
            "match_reason": getattr(c, "ai_reason", "") or build_remark_from_case(
                c, include_log=False
            ),
            "log_file": c.log_file or "",
            # 用例执行后由执行器写入：耗时与执行时间（未执行则为 0 / 空）
            "duration_seconds": float(c.duration_seconds or 0.0),
            "test_date": c.test_date or "",
        })

    def count(status: str) -> int:
        return sum(
            1 for r in results
            if (r.get("status") or "").upper() == status
        )

    total = len(results)
    pass_count = count("PASS")
    fail_count = count("FAIL")
    block_count = count("BLOCK")
    na_count = count("NA")
    nt_count = count("NT")
    review_count = count("REVIEW")
    pass_rate = round(pass_count / total * 100, 1) if total else 0

    sheets: List[str] = []
    for c in cases:
        sheet = str(c.source_sheet or "").strip()
        if sheet and sheet not in sheets:
            sheets.append(sheet)

    # 执行时间：优先用本次任务的时间范围；没有任务时回退到用例记录的执行时间
    case_times = sorted(
        t for t in (str(c.test_date or "").strip() for c in cases) if t
    )
    started_at = getattr(task, "started_at", None) or (
        case_times[0] if case_times else datetime.now().isoformat()
    )
    ended_at = getattr(task, "ended_at", None) or (
        case_times[-1] if case_times else datetime.now().isoformat()
    )
    duration = 0.0
    try:
        duration = max(
            (datetime.fromisoformat(ended_at) - datetime.fromisoformat(started_at))
            .total_seconds(),
            0.0,
        )
    except Exception:
        duration = 0.0
    # 总耗时按选中用例实际耗时之和统计（起止时间可能缺失或只覆盖部分用例）
    case_duration = sum(float(c.duration_seconds or 0.0) for c in cases)
    if case_duration > 0:
        duration = case_duration

    workbook = os.path.splitext(
        os.path.basename(session.excel_path or "")
    )[0]

    run_data = {
        "run_id": getattr(task, "task_id", "") or "",
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": duration,
        "test_version": getattr(workspace, "test_version", "") or "",
        "tester_name": getattr(workspace, "tester_name", "") or "",
        "excel_filename": workbook,
        "sheets_used": ", ".join(sheets),
        "total_count": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "block_count": block_count,
        "na_count": na_count,
        "nt_count": nt_count,
        "review_count": review_count,
        "pass_rate": pass_rate,
    }

    content = ReportGenerator().generate_summary_report(run_data, results)

    loop = asyncio.get_event_loop()
    store = get_history_store()
    # 只有本次任务确实已写入执行历史时才关联 run_id，避免外键约束失败
    run_id = None
    task_id = getattr(task, "task_id", "")
    if task_id:
        existing = await loop.run_in_executor(None, store.get_run, task_id)
        if existing:
            run_id = task_id

    version = run_data["test_version"]
    date = started_at[:10]
    report_data = {
        "report_id": uuid4().hex,
        "run_id": run_id,
        "project_id": getattr(session, "project_id", "") or "",
        "title": f"摘要报告 — {version or '未知版本'} — {date}（{total} 条用例）",
        "report_type": "summary",
        "format": "html",
        "content": content,
        "total_count": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "pass_rate": pass_rate,
        "tester_name": run_data["tester_name"],
        "test_version": version,
    }
    await loop.run_in_executor(None, store.save_report, report_data)
    return report_data


@router.get("/reports")
async def list_reports(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    project_id: str = Query(""),
):
    """获取报告列表（可按 project_id 过滤）。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    reports, total = await loop.run_in_executor(
        None, store.list_reports, limit, offset, project_id
    )
    return {"reports": reports, "total": total}


@router.get("/reports/{report_id}/export")
async def export_report(
    report_id: str,
    format: str = Query("html", regex="^(html|xlsx)$"),
):
    """导出报告为 HTML 或 Excel。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    report = await loop.run_in_executor(None, store.get_report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")

    if format == "html":
        content = report.get("content", "")
        filename = f"{report.get('title', 'report')}.html"
        # RFC 5987: 中文文件名需要 URL 编码，否则 latin-1 编码崩溃
        from urllib.parse import quote
        encoded_filename = quote(filename)
        return Response(
            content=content.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
            },
        )
    else:
        # xlsx 导出
        import io
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment

        run_id = report.get("run_id")
        results = []
        if run_id:
            results = await loop.run_in_executor(None, store.get_run_results, run_id)

        wb = Workbook()
        ws = wb.active
        ws.title = "测试摘要"
        ws["A1"] = "测试报告"
        ws["A1"].font = Font(bold=True, size=14)
        ws["A3"] = "测试人员"
        ws["B3"] = report.get("tester_name", "")
        ws["A4"] = "测试版本"
        ws["B4"] = report.get("test_version", "")
        ws["A5"] = "总计"
        ws["B5"] = report.get("total_count", 0)
        ws["A6"] = "通过"
        ws["B6"] = report.get("pass_count", 0)
        ws["A7"] = "失败"
        ws["B7"] = report.get("fail_count", 0)
        ws["A8"] = "通过率"
        ws["B8"] = f"{report.get('pass_rate', 0)}%"

        if results:
            ws_results = wb.create_sheet("测试结果")
            headers = ["用例编号", "描述", "优先级", "状态", "实际结果", "预期结果"]
            header_fill = PatternFill(start_color="E8ECF4", end_color="E8ECF4", fill_type="solid")
            for col_idx, header in enumerate(headers, 1):
                cell = ws_results.cell(row=1, column=col_idx, value=header)
                cell.font = Font(bold=True)
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center")

            for row_idx, r in enumerate(results, 2):
                ws_results.cell(row=row_idx, column=1, value=r.get("case_id", ""))
                ws_results.cell(row=row_idx, column=2, value=r.get("description", ""))
                ws_results.cell(row=row_idx, column=3, value=r.get("priority", ""))
                status_cell = ws_results.cell(row=row_idx, column=4, value=r.get("status", ""))
                status_val = (r.get("status", "")).upper()
                if status_val == "PASS":
                    status_cell.font = Font(color="36B37E", bold=True)
                elif status_val == "FAIL":
                    status_cell.font = Font(color="DE350B", bold=True)
                ws_results.cell(row=row_idx, column=5, value=r.get("actual_result", ""))
                ws_results.cell(row=row_idx, column=6, value=r.get("expected_result", ""))

            for col in range(1, 7):
                ws_results.column_dimensions[chr(64 + col)].width = 20

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        filename = f"{report.get('title', 'report')}.xlsx"
        from urllib.parse import quote
        encoded_filename = quote(filename)
        return Response(
            content=buf.read(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
            },
        )


@router.get("/reports/{report_id}")
async def get_report_detail(report_id: str):
    """获取单个报告（含完整内容）。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    report = await loop.run_in_executor(None, store.get_report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report


@router.get("/profiles")
async def list_platform_profiles():
    """列出 runtime/profiles 下三层 profile（只读，Phase 0）。"""
    from app.core import profile_schema

    data = profile_schema.list_profiles()
    data["known_oracles"] = profile_schema.known_oracles()
    return data


# 注意：必须放在 /profiles/{layer}/{name} 之前
@router.get("/profiles/resolve")
async def resolve_platform_profile(project_id: str = Query("", description="空 = 仅 defaults")):
    """按项目合并 defaults → board → project，返回生效配置与每个键的来源。

    同时给出 consumption：哪些键真正进了执行链路。未生效的键带上原因，
    避免"改了配置却没效果"却查不出所以然。
    """
    from app.core import creator_store, profile_consumption, profile_schema

    if not project_id:
        preview = profile_schema.resolve_preview("")
        preview["consumption"] = profile_consumption.summarize(preview["merged"])
        preview["keys"] = profile_consumption.annotate_keys(preview["merged"])
        return preview

    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    profile_ref = profile_schema.project_profile_ref(project)
    board_ref = ((project.get("test") or {}).get("board") or "").strip()

    inline = profile_schema.project_criteria_ref(project)
    if isinstance(inline, dict):
        # 项目用界面表单配置：没有文件层可合并，直接把内联结果当生效配置，
        # 否则页面上会显示一套与执行器无关的默认值，反而误导
        from app.core import test_profile

        merged = test_profile.load_profile(inline)
        preview = {
            "layers": ["项目内联配置"],
            "merged": merged,
            "origins": {},
            "skipped": [],
            "project_id": project_id,
            "profile": "",
            "board": "",
            "source": "inline",
        }
        preview["consumption"] = profile_consumption.summarize(preview["merged"])
        preview["keys"] = profile_consumption.annotate_keys(preview["merged"])
        return preview

    try:
        preview = profile_schema.resolve_preview(profile_ref, board=board_ref)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    preview["project_id"] = project_id
    preview["profile"] = profile_ref
    preview["board"] = board_ref
    preview["source"] = "file"
    preview["consumption"] = profile_consumption.summarize(preview["merged"])
    preview["keys"] = profile_consumption.annotate_keys(preview["merged"])
    return preview


@router.get("/profiles/export")
async def export_platform_profile(project_id: str = Query("", description="空 = 仅导出 defaults"),
                                  write_draft: bool = Query(False, description="是否同时落 _drafts/projects/")):
    """把三层合并结果导出成一份自包含的 profile（不再引用其他层）。"""
    from app.core import creator_store, profile_diff, profile_gen, profile_schema

    profile_ref = ""
    board_ref = ""
    if project_id:
        project = creator_store.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="项目不存在")
        profile_ref = profile_schema.project_profile_ref(project)
        board_ref = ((project.get("test") or {}).get("board") or "").strip()

    try:
        preview = profile_schema.resolve_preview(profile_ref, board=board_ref)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    stem = ""
    if profile_ref:
        stem = os.path.splitext(os.path.basename(profile_ref))[0]
    single = profile_diff.export_single_file(preview["merged"], name=stem or "defaults")
    result = {
        "profile": single,
        "layers": preview["layers"],
        "skipped": preview["skipped"],
    }
    if write_draft:
        try:
            result["draft"] = profile_gen.save_draft(
                single, layer="projects", name=f"{stem or 'defaults'}-single")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.post("/profiles/{layer}/{name}/import-board-profile")
async def import_platform_board_profile(
    layer: str,
    name: str,
    overwrite: bool = Query(False, description="目标已存在时是否覆盖"),
    file: UploadFile = File(..., description="参考格式的板卡 yaml"),
):
    """导入参考 skill 格式的板卡 profile，规范化后写入 boards/<name>.yaml。"""
    from app.core import profile_schema

    flag = file if isinstance(file, UploadFile) else None
    if flag is not None:
        raw = await flag.read()
    else:
        # 依赖注入默认值（python-multipart 未安装等场景）下按原始值兜底
        raw = getattr(file, "file", file)
        if hasattr(raw, "read"):
            raw = await raw.read() if asyncio.iscoroutinefunction(raw.read) else raw.read()
    try:
        content = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="板卡 profile 必须是 UTF-8 文本")

    rel = f"{layer}/{name}"
    if not rel.endswith(".yaml"):
        rel += ".yaml"
    try:
        return profile_schema.import_board_profile(rel, content, overwrite=overwrite)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ProfileSkillImportRequest(BaseModel):
    """项目 skill 包导入：目录 → profile 草稿。"""
    path: str = Field(..., description="包目录的绝对路径，内含 skill.yaml")
    name: str = Field("", description="草稿名，空则用包里的 name")
    write_board: bool = Field(False, description="是否同时把板卡落 _drafts/boards/")
    save: bool = Field(True, description="是否把项目草稿写入 _drafts/projects/")

    model_config = {"extra": "ignore"}


@router.post("/profiles/import-project-skill")
async def import_project_skill(payload: ProfileSkillImportRequest):
    """把一个项目的 skill 包目录导入成项目 profile 草稿。

    包里的物理事实（mask 位）缺失时登记到 pending_fields，不编造。
    """
    from app.core import profile_gen, profile_skill

    path = (payload.path or "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="需要项目 skill 包目录 path")
    try:
        loaded = profile_skill.load_skill_dir(path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    built = profile_skill.build_import(loaded)
    stem = payload.name or built["project"].get("name") or "draft"
    result = {
        "name": stem,
        "board": built["board"],
        "project": built["project"],
        "pending_fields": built["pending_fields"],
        "warnings": built["warnings"],
    }
    try:
        if payload.save:
            result["draft"] = profile_gen.save_draft(
                built["project"], layer="projects", name=stem)
        if payload.write_board and built["board"] is not None:
            result["board_draft"] = profile_gen.save_draft(
                built["board"], layer="boards", name=stem)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.get("/profiles/diff-fields")
async def list_profile_diff_fields():
    """差异表单字段清单：把 profile 键路径翻译成业务问题，供前端渲染。"""
    from app.core import profile_diff

    return {"fields": profile_diff.diff_fields()}


class ProfileDiffDraftRequest(BaseModel):
    """业务问题答案 → 项目 profile 草稿。"""
    answers: dict = Field(default_factory=dict, description="key → 界面值（百分比填 0~100）")
    name: str = Field("", description="草稿名，空则用 draft")
    team: str = Field("", description="项目名，仅用于草稿文件名")
    save: bool = Field(True, description="是否写入 runtime/profiles/_drafts/projects/")

    model_config = {"extra": "ignore"}


@router.post("/profiles/diff-draft")
async def build_profile_diff_draft(payload: ProfileDiffDraftRequest):
    """把「老化多久、偏差多少」这类业务回答翻译成项目 profile 草稿。

    只产出 `_drafts/projects/`，不碰正式文件；返回 issues 说明被拒绝的项。
    """
    from app.core import profile_diff, profile_gen

    applied = profile_diff.apply_answers(payload.answers)
    draft = profile_diff.build_project_file(
        applied["overrides"], name=payload.name or payload.team or "draft")
    result = {
        "overrides": applied["overrides"],
        "draft_data": draft,
        "pending_fields": applied["pending_fields"],
        "issues": applied["issues"],
    }
    if payload.save:
        try:
            result["draft"] = profile_gen.save_draft(
                draft, layer="projects", name=payload.name or payload.team or "draft")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.get("/profiles/credentials")
async def resolve_platform_credentials(request: Request, project_id: str = Query(..., min_length=1)):
    """预览项目的生效连接凭据：板卡 profile 优先，空则回落当前会话 SSH 配置。"""
    from app.core import creator_store, profile_schema, test_profile

    project = creator_store.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")

    profile_ref = profile_schema.project_profile_ref(project)
    inline = profile_schema.project_criteria_ref(project)
    criteria_is_dict = isinstance(inline, dict)
    board_ref = ((project.get("test") or {}).get("board") or "").strip()
    if criteria_is_dict and isinstance(inline.get("board"), dict):
        # 内联判据自带 board 段：直接用，不再找板卡文件
        board = test_profile.normalize_inline_board(inline)
        if isinstance(inline.get("middle"), dict):
            board["middle"] = inline["middle"]
    else:
        board = test_profile.load_board(board_ref)
        if not board and profile_ref:
            # 项目 profile 没单独写 board 时，沿用 profile 里内嵌的 board 段
            board = {"board": (test_profile.load_profile(profile_ref) or {}).get("board") or {}}

    session = request.state.session
    result = profile_schema.resolve_board_credentials(board, session.ssh_config)
    result.update({
        "project_id": project_id,
        "profile": profile_ref,
        "board_profile": "" if criteria_is_dict else board_ref,
        "criteria_source": "inline" if criteria_is_dict else "file",
    })
    return result


@router.get("/profiles/{layer}/{name}")
async def get_platform_profile(layer: str, name: str):
    """读单个 profile：原文 + 校验结果。"""
    from app.core import profile_schema

    rel = f"{layer}/{name}"
    if not rel.endswith(".yaml"):
        rel += ".yaml"
    try:
        with open(profile_schema._abs_path(rel), encoding="utf-8") as f:
            content = f.read()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError:
        raise HTTPException(status_code=404, detail=f"profile 不存在: {rel}")
    try:
        validation = profile_schema.validate_file(rel)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"profile 不存在: {rel}")
    return {
        "path": rel,
        "layer": validation["layer"],
        "name": validation["name"],
        "content": content,
        "validation": validation,
    }


@router.post("/profiles/{layer}/{name}/validate")
async def validate_platform_profile(layer: str, name: str):
    """重新校验单个 profile（只读）。"""
    from app.core import profile_schema

    rel = f"{layer}/{name}"
    if not rel.endswith(".yaml"):
        rel += ".yaml"
    try:
        return profile_schema.validate_file(rel)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ---------------------------------------------------------------------------
# Phase 3：配置生成与探测回填（只产出草稿，不覆盖正式 profile）
# ---------------------------------------------------------------------------


class ProfileGenerateRequest(BaseModel):
    platform_path: str = Field("", description="板端/本地的 *_platform.json 路径")
    platform: Optional[dict] = Field(None, description="直接传平台 JSON 内容")
    name: str = Field("", description="草稿名，空则用 draft")
    host: str = Field("", description="板卡 IP；空则留 ★ 占位")
    workdir: str = Field("~/cbn")
    layer: str = Field("boards", description="草稿落层：boards / projects")
    case_files: List[str] = Field(default_factory=list, description="用例 Excel 路径")
    save: bool = Field(True, description="是否写入 runtime/profiles/_drafts/")

    model_config = {"extra": "ignore"}


@router.post("/profiles/generate")
async def generate_platform_profile(payload: ProfileGenerateRequest):
    """平台 JSON → 板卡骨架 + 用例库 → criterion_mapping 草稿。"""
    from app.core import profile_gen, test_profile

    platform = payload.platform
    if platform is None:
        path = (payload.platform_path or "").strip()
        if not path:
            raise HTTPException(status_code=400, detail="需要 platform_path 或 platform 内容")
        if not os.path.isfile(path):
            raise HTTPException(status_code=404, detail=f"平台 JSON 不存在: {path}")
        try:
            with open(path, encoding="utf-8") as f:
                platform = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=f"平台 JSON 读取失败：{exc}")
    if not isinstance(platform, dict):
        raise HTTPException(status_code=400, detail="平台 JSON 顶层必须是对象")

    skeleton = profile_gen.generate_board_skeleton(
        platform, name=payload.name, host=payload.host, workdir=payload.workdir)
    criteria = profile_gen.generate_criterion_draft(
        files=payload.case_files, defaults=test_profile.load_profile(""))

    result = {
        "skeleton": skeleton,
        "criteria": criteria,
        "pending_fields": skeleton.get("pending_fields", []),
    }
    if payload.save:
        try:
            result["draft"] = profile_gen.save_draft(
                skeleton, layer=payload.layer, name=payload.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return result


class ProfileProbeRequest(BaseModel):
    skeleton: Optional[dict] = Field(None, description="待回填的骨架；空则用 platform JSON 现生成")
    platform_path: str = Field("")
    stream_cmd: str = Field("", description="起流命令，含 -m 的 mask 组")
    positions: List[int] = Field(default_factory=list, description="指定探测的位；空则取命令里点亮的位")
    name: str = Field("")
    save: bool = Field(True, description="是否把回填结果写入 _drafts/")

    model_config = {"extra": "ignore"}


@router.post("/profiles/probe")
async def probe_platform_board(payload: ProfileProbeRequest, request: Request):
    """连板上逐位探测 mask 可用性，回填骨架的 ★ 字段（采集，非生成）。"""
    from app.core import probe_board, profile_gen

    stream_cmd = (payload.stream_cmd or "").strip()
    if not stream_cmd:
        raise HTTPException(status_code=400, detail="需要起流命令 stream_cmd")

    skeleton = payload.skeleton
    if skeleton is None:
        platform = {}
        path = (payload.platform_path or "").strip()
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    platform = json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=400, detail=f"平台 JSON 读取失败：{exc}")
        skeleton = profile_gen.generate_board_skeleton(
            platform if isinstance(platform, dict) else {},
            name=payload.name,
            host=((payload.skeleton or {}).get("board") or {}).get("host", ""),
        )

    board = (skeleton or {}).get("board") or {}
    workdir = board.get("workdir") or "~/cbn"
    session = request.state.session
    try:
        runner = probe_board.make_ssh_runner(session.ssh_config, workdir=workdir)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    try:
        report = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: probe_board.build_probe_report(
                skeleton, stream_cmd, runner, payload.positions or None),
        )
    finally:
        manager = getattr(runner, "manager", None)
        if manager is not None:
            manager.disconnect()

    if payload.save:
        try:
            report["draft"] = profile_gen.save_draft(
                report, layer="boards", name=payload.name or (skeleton.get("name") or ""))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return report


class ProfileAIGenerateRequest(BaseModel):
    """AI 生成 profile 草稿（C）：资料 → 草稿，物理事实一律留 ★ 占位。"""
    description: str = Field("", description="项目/板卡的文字说明")
    files: List[str] = Field(default_factory=list, description="参考资料文件名（只给名字，不读内容）")
    cases: List[dict] = Field(default_factory=list, description="用例清单：[{expected_result}]")
    case_files: List[str] = Field(default_factory=list, description="用例 Excel 路径，用于统计判据类型")
    platform: Optional[dict] = Field(None, description="平台 JSON，用于确定性骨架")
    platform_path: str = Field("", description="平台 JSON 路径")
    name: str = Field("", description="草稿名")
    host: str = Field("", description="板卡 IP（人工给的，不是 AI 编的）")
    layer: str = Field("projects", description="草稿落层：projects / boards")
    save: bool = Field(True, description="是否写入 _drafts/（校验不通过时不写）")
    use_ai: bool = Field(True, description="关闭时只生成确定性骨架，不调模型")

    model_config = {"extra": "ignore"}


@router.post("/profiles/ai-generate")
async def ai_generate_profile(payload: ProfileAIGenerateRequest, request: Request):
    """用 AI 起草 profile，产物只进 _drafts/，且必须通过校验才落盘。

    AI 只负责判据与语义提示；板卡型号、host、mask 位由 profile_gen 或人工
    决定。AI 不可用时退化为确定性骨架（ai.error 里说明原因），不阻断。
    """
    from app.core import profile_ai_gen, profile_gen, profile_schema, test_profile

    platform = payload.platform
    if platform is None:
        path = (payload.platform_path or "").strip()
        if path:
            if not os.path.isfile(path):
                raise HTTPException(status_code=404, detail=f"平台 JSON 不存在: {path}")
            try:
                with open(path, encoding="utf-8") as f:
                    platform = json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=400, detail=f"平台 JSON 读取失败：{exc}")

    skeleton = profile_gen.generate_board_skeleton(
        platform if isinstance(platform, dict) else {},
        name=payload.name, host=payload.host)

    case_summary = profile_gen.generate_criterion_draft(
        files=payload.case_files or [], cases=payload.cases or [],
        defaults=test_profile.load_profile(""))

    ai_meta: dict = {"used": False}
    clean: dict = {"data": {}, "dropped": [], "pending": []}
    if payload.use_ai:
        service = _get_ai_service(request.state.session)
        if not service.enabled:
            ai_meta = {"used": False, "error": "AI 功能未启用（配置页开启后可用）"}
        elif service.provider is None:
            ai_meta = {"used": False, "error": "AI Provider 配置不完整（缺少 API Key？）"}
        else:
            prompt = profile_ai_gen.build_prompt(
                description=payload.description, files=payload.files,
                case_summary=case_summary, skeleton_hint=skeleton)
            resp = await service.provider.complete(
                system_prompt=profile_ai_gen.SYSTEM_PROMPT,
                user_prompt=prompt, temperature=0.2, max_tokens=4096)
            if not resp.ok:
                ai_meta = {"used": False, "error": f"AI 调用失败: {resp.error}"}
            else:
                parsed = profile_ai_gen.parse_response(resp.content)
                if parsed is None:
                    ai_meta = {"used": False, "error": "AI 返回的不是 JSON，已改为只出骨架",
                               "raw": resp.content[:300]}
                else:
                    clean = profile_ai_gen.sanitize(parsed.get("draft") or parsed)
                    ai_meta = {
                        "used": True, "model": resp.model,
                        "tokens": resp.input_tokens + resp.output_tokens,
                        "needs_review": parsed.get("needs_review") or [],
                        "notes": parsed.get("notes") or "",
                    }

    draft = profile_ai_gen.merge_with_skeleton(clean["data"], skeleton)
    draft["pending_fields"] = list(dict.fromkeys(draft.get("pending_fields") or []))

    validation = profile_ai_gen.validate_draft_payload(
        draft, f"{payload.layer}/{payload.name or 'draft'}.yaml")
    result = profile_ai_gen.summarize_result(draft, clean, ai_meta)
    result.update({
        "criterion_summary": case_summary,
        "validation": validation,
    })
    if payload.save:
        if not validation["ok"]:
            result["saved"] = None
            result["save_error"] = "草稿未通过校验，未写盘；请先修正 issues"
        else:
            try:
                result["saved"] = profile_gen.save_draft(
                    draft, layer=payload.layer, name=payload.name)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
    return result


class DryRunRequest(BaseModel):
    """dry-run 请求：不连板，用会话里已选中的用例跑完整判定链。"""
    case_ids: List[str] = Field(default_factory=list, description="case_key；空则用已选用例")
    project_id: str = Field("", description="项目外壳，用它引用的 profile / board")
    profile: str = Field("", description="直接指定项目 profile；空则取项目 test.profile")
    board: str = Field("", description="直接指定板卡 profile；空则取项目 test.board")
    probe_board: bool = Field(False, description="SSH 已连接时可只读探测板端文件是否存在")

    model_config = {"extra": "ignore"}


def _dry_run_one(case: dict, parser, profile, board, board_name: str,
                 workspace=None, ai_parsed_steps: Optional[dict] = None,
                 project_id: str = "") -> dict:
    """单条用例的 dry-run：预检 → 判据解析 → 造输出 → 匹配 → 状态映射。"""
    from app.core import dry_run, hardware_match, unresolved_check

    payload = {
        "test_steps": case.get("test_steps", ""),
        "expected_result": case.get("expected_result", ""),
        "prerequisites": case.get("prerequisites", ""),
        "description": case.get("description", ""),
    }
    row = {
        "case_key": case.get("case_key") or case.get("case_id", ""),
        "case_id": case.get("case_id", ""),
        "keywords": [],
        "simulated_output": "",
        "hardware_match": "",
        "hardware_reason": "",
        "export_status": "",
    }

    # 执行前可执行性预检：命令生成 / 占位符 / 板端文件依赖（每项独立，异常不打断报告）
    checks: dict = {}
    try:
        checks["command"] = dry_run.check_command(case, workspace=workspace,
                                                  ai_parsed_steps=ai_parsed_steps)
    except Exception as exc:
        checks["command"] = {"level": "blocking", "message": f"命令检查异常：{exc}",
                             "command_preview": ""}
    try:
        checks["params"] = dry_run.check_placeholders(case, profile=profile)
    except Exception as exc:
        checks["params"] = {"level": "ok", "unresolved": [], "message": f"占位符检查异常：{exc}"}
    try:
        checks["board_files"] = dry_run.check_board_files(case, board=board, project_id=project_id)
    except Exception as exc:
        checks["board_files"] = {"level": "unknown", "missing": [], "unknown": [],
                                 "message": f"板端文件检查异常：{exc}"}
    warnings = [c.get("message", "") for c in checks.values()
                if c.get("level") in ("warning", "unknown") and c.get("message")]
    blocking = any(c.get("level") == "blocking" for c in checks.values())
    row.update({"checks": checks, "blocking": blocking, "warnings": warnings})

    try:
        unresolved, reason = unresolved_check.check_unresolved(payload)
    except Exception as exc:  # 预检异常不能打断整份报告
        unresolved, reason = False, ""
        row["match_reason"] = f"可执行性预检异常：{exc}"
    if unresolved:
        from app.core.excel_handler import ExcelHandler
        row.update({"status": "Unresolved", "match_reason": reason,
                    "export_status": ExcelHandler.export_status("Unresolved")})
        return row

    if board:
        try:
            verdict = hardware_match.check_hardware_match(payload, board)
            row["hardware_match"] = verdict.get("hardware_match", "")
            row["hardware_reason"] = verdict.get("reason", "")
        except Exception as exc:
            row["hardware_reason"] = f"硬件匹配校验异常：{exc}"

    keywords = dry_run.extract_expected_keywords(payload["expected_result"])
    simulated = dry_run.synthesize_output(case, keywords)
    row["keywords"] = keywords
    row["simulated_output"] = simulated

    try:
        criteria = parser.parse(payload["expected_result"])
        matched = parser.match(criteria, simulated, 0)
        passed = matched.passed
        reason = matched.reason or ""
        confidence = getattr(matched, "confidence", 0.0)
    except Exception as exc:
        row.update({"status": "Review", "match_reason": f"判据解析异常：{exc}"})
        return row

    if passed is None:
        status = "Review"
    elif passed:
        status = "Pass"
    else:
        status = "Fail"
    row["status"] = status
    row["match_reason"] = reason
    row["confidence"] = float(confidence or 0.0)

    # 状态映射：走 Excel 出口的同一张表，确保转成 NT/BLOCK 后不破统计恒等式
    from app.core.excel_handler import ExcelHandler
    row["export_status"] = ExcelHandler.export_status(row["status"])
    if row["hardware_match"] == "mismatch":
        row["export_status"] = ExcelHandler.export_status("HwMismatch")
    return row


@router.post("/execute/dry-run")
async def dry_run_execution(payload: DryRunRequest, request: Request):
    """Phase 5：假 SSH 跑完整链路，板子不在线也能验证契约。

    读用例 → 硬件匹配 → 判据解析 → 模拟输出 → 判定 → 状态映射。
    只读，不改会话状态、不落执行记录。
    """
    from app.core import dry_run as dry_run_mod
    from app.core import profile_schema, test_profile
    from app.core.expected_parser import ExpectedResultParser

    session = request.state.session
    _ensure_session_cases_from_project(session, payload.project_id or "")
    cases = list(session.test_cases or [])
    if not cases:
        raise HTTPException(status_code=400, detail="请先上传用例文件")

    if payload.case_ids:
        wanted = set(payload.case_ids)
        cases = [c for c in cases
                 if c.get("case_key") in wanted or c.get("case_id") in wanted]
    else:
        cases = [c for c in cases if c.get("selected", False)] or cases
    if not cases:
        raise HTTPException(status_code=400, detail="请至少选择一条要验证的测试用例")

    project_id = payload.project_id or getattr(session, "project_id", "") or ""
    profile_path = payload.profile
    board_path = payload.board
    if project_id:
        try:
            from app.core import creator_store, profile_schema
            proj = creator_store.get_project(project_id) or {}
            test_block = proj.get("test") or {}
            # 内联判据优先于文件引用；未填时保持原来的 test.profile 行为
            inline = profile_schema.project_criteria_ref(proj)
            if isinstance(inline, dict):
                profile_path = inline
                if not payload.board:
                    board_path = ""
            else:
                profile_path = profile_path or inline or ""
                board_path = board_path or test_block.get("board", "") or ""
        except Exception:
            pass

    # 内联判据是 dict，不是文件引用：报告里给字符串标签，别再塞对象
    inline_profile = isinstance(profile_path, dict)
    profile_label = "项目内联配置" if inline_profile else str(profile_path or "")

    board = {}
    try:
        board = test_profile.load_board(board_path) if board_path else {}
        profile = test_profile.load_profile(profile_path)
        threshold = test_profile.keyword_threshold(profile)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"profile 加载失败：{exc}")

    layers: list[str] = []
    skipped: list[dict] = []
    try:
        preview = profile_schema.resolve_preview("" if inline_profile else profile_path, board_path)
        layers = preview.get("layers") or []
        skipped = preview.get("skipped") or []
    except Exception:
        pass

    parser = ExpectedResultParser(keyword_threshold=threshold)
    ai_parsed = getattr(session, "ai_parsed_steps", {}) or {}
    rows = [_dry_run_one(c, parser, profile, board, board_path,
                         workspace=session.workspace, ai_parsed_steps=ai_parsed,
                         project_id=project_id) for c in cases]
    report = dry_run_mod.build_contract_report(
        cases, rows, profile_layers=layers,
        board_name=(board or {}).get("name") or board_path,
        skipped=skipped,
    )
    report.update({
        "profile": profile_label,
        "profile_source": "inline" if inline_profile else "file",
        "board": (board or {}).get("name") or board_path,
        "keyword_threshold": threshold,
    })
    return report


class ProfileTuneRequest(BaseModel):
    run_ids: List[str] = Field(default_factory=list, description="只分析这些执行记录；空则取最近 N 次")
    limit: int = Field(10, ge=1, le=50, description="未指定 run_ids 时取最近多少次执行")
    chapter: str = Field("", description="限定某个项目，避免跨项目混样本")
    criterion_mapping: Optional[dict] = Field(None, description="当前判据配置；空则用 defaults")
    use_ai: bool = Field(True, description="是否请求 LLM 解释；false 或 AI 不可用时只用本地统计")
    name: str = Field("")
    save: bool = Field(True, description="是否把建议写入 _drafts/")

    model_config = {"extra": "ignore"}


@router.post("/profiles/tune")
async def tune_platform_thresholds(payload: ProfileTuneRequest, request: Request):
    """Phase 3.6：从历史执行记录里筛环境噪音 Fail，给出 threshold/tolerance 建议。

    建议只写进 `_drafts/`，不改正式 profile。AI 不可用时回退为本地统计。
    """
    from app.core import profile_gen, test_profile, threshold_tuning
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()

    run_ids = [r for r in (payload.run_ids or []) if r]
    if not run_ids:
        runs, _ = await loop.run_in_executor(
            None, lambda: store.list_runs(limit=payload.limit, project_id=payload.chapter))
        run_ids = [r.get("run_id", "") for r in runs if r.get("run_id")]

    results: list[dict] = []
    for run_id in run_ids:
        results.extend(await loop.run_in_executor(None, store.get_run_results, run_id))

    defaults = test_profile.load_profile("") or {}
    mapping = payload.criterion_mapping
    if not isinstance(mapping, dict):
        mapping = defaults.get("criterion_mapping") or {}

    samples = threshold_tuning.collect_samples(results)
    ai_advice = None
    if payload.use_ai and samples:
        try:
            service = _get_ai_service(request.state.session)
            advice = await service.suggest_threshold_tuning(mapping, samples)
            if isinstance(advice, dict) and not advice.get("_error"):
                ai_advice = advice
        except Exception as exc:  # AI 失败不影响统计结论
            logger.warning("阈值调优 AI 调用失败，回退本地统计: %s", exc)

    report = threshold_tuning.build_tuning_report(
        results, mapping, defaults.get("criterion_mapping") or {}, ai_advice)
    report.update({
        "run_ids": run_ids,
        "result_count": len(results),
        "criterion_mapping": mapping,
    })
    if isinstance(ai_advice, dict):
        report["ai_model"] = ai_advice.get("_model", "")

    if payload.save and report["suggestions"]:
        try:
            report["draft"] = profile_gen.save_draft(
                {"name": payload.name or "threshold-tuning",
                 "criterion_mapping": mapping,
                 "threshold_suggestions": report["suggestions"]},
                layer="projects", name=payload.name or "threshold-tuning")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return report


@router.delete("/reports/{report_id}")
async def delete_report_endpoint(report_id: str):
    """删除一个报告。"""
    from app.core.history_store import get_history_store

    loop = asyncio.get_event_loop()
    store = get_history_store()
    found = await loop.run_in_executor(None, store.delete_report, report_id)
    if not found:
        raise HTTPException(status_code=404, detail="报告不存在")
    return {"message": "报告已删除"}

