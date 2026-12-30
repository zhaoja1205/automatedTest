"""
FastAPI 后端主入口。

提供：
- REST API：用例管理、Excel 上传/下载、SSH 配置、执行控制
- WebSocket：实时日志推送、执行进度、人工确认

支持多会话：每个浏览器标签页自动分配独立 session，
各自拥有 SSH 连接、用例列表、配置、执行状态。
"""
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.session_store import SessionStore, is_valid_session_id
from app.core.image_store import resolve_client_ip
from app.core.config_store import ConfigStore
from app.core.test_case import CleanupConfig
from app.core.file_cleanup import cleanup_old_uploads
from app.api.routes import router as api_router
from app.api.casegen_routes import router as casegen_router
from app.api.aspice_routes import router as aspice_router
from app.api.classdiag_routes import router as classdiag_router
from app.api.seqdiag_routes import router as seqdiag_router
from app.api.plantuml_routes import router as plantuml_router
from app.api.merge_routes import router as merge_router
from app.api.unit_run_routes import router as unit_run_router
from app.api.unit_report_routes import router as unit_report_router
from app.api.integration_routes import router as integration_router
from app.api.project_stage_routes import router as project_stage_router
from app.api.stage_version_routes import router as stage_version_router
from app.api.project_trace_routes import router as project_trace_router
from app.api.platform_routes import router as platform_router
from app.api.integration_report_routes import router as integration_report_router

# 全局 session 注册表（替代原来的单 app_state）
session_store = SessionStore()


async def _cleanup_loop():
    """后台定时清理超时 session（每 5 分钟检查，1 小时无活动的移除）"""
    while True:
        await asyncio.sleep(300)
        try:
            removed = await session_store.cleanup_stale(timeout=3600)
            if removed:
                print(f"[SessionCleanup] 清理了 {len(removed)} 个过期 session: {removed}")
        except Exception as e:
            print(f"[SessionCleanup] 异常: {e}")


# 全局清理配置 store
_cleanup_config_store = ConfigStore(base_dir="runtime")


async def _file_cleanup_loop():
    """后台定时清理过期上传文件（按配置的保留天数和检查间隔）"""
    # 启动后延迟 60 秒再首次检查，避免与应用初始化冲突
    await asyncio.sleep(60)
    while True:
        try:
            config = _cleanup_config_store.load(
                "cleanup_config", CleanupConfig, CleanupConfig()
            )
            if config.enabled:
                removed = cleanup_old_uploads(config.retention_days)
                if removed:
                    print(
                        f"[FileCleanup] 清理了 {removed} 个过期文件/目录"
                        f"（保留 {config.retention_days} 天）"
                    )
            # 按配置的间隔休眠
            await asyncio.sleep(config.check_interval_hours * 3600)
        except Exception as e:
            print(f"[FileCleanup] 异常: {e}")
            await asyncio.sleep(3600)  # 出错后 1 小时重试


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    os.makedirs("uploads", exist_ok=True)
    os.makedirs("logs", exist_ok=True)
    os.makedirs("runtime", exist_ok=True)
    os.makedirs("runtime/creator_projects", exist_ok=True)
    os.makedirs("runtime/classdiag_projects", exist_ok=True)
    os.makedirs("runtime/seqdiag_projects", exist_ok=True)
    os.makedirs("uploads/merge", exist_ok=True)

    # 修复旧版本遗留的执行记录（保存时 ended_at 为空导致耗时恒为 0）
    try:
        from app.core.history_store import get_history_store

        repaired = get_history_store().backfill_durations_from_execution_logs()
        if repaired:
            print(f"[History] 修复 {repaired} 条执行记录的耗时/状态")
    except Exception as exc:  # 修复失败不影响启动
        print(f"[History] 修复执行记录失败: {exc}")

    cleanup_task = asyncio.create_task(_cleanup_loop())
    file_cleanup_task = asyncio.create_task(_file_cleanup_loop())
    yield
    # 关闭清理
    cleanup_task.cancel()
    file_cleanup_task.cancel()
    session_store.shutdown_all()


app = FastAPI(
    title="测试执行管理系统",
    version="4.0.0",
    lifespan=lifespan,
)

# CORS（允许自定义 header X-Session-ID）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

app.include_router(api_router, prefix="/api")
app.include_router(casegen_router, prefix="/api/casegen")
app.include_router(aspice_router, prefix="/api/aspice")
app.include_router(classdiag_router, prefix="/api/classdiag")
app.include_router(seqdiag_router, prefix="/api/seqdiag")
app.include_router(plantuml_router, prefix="/api/plantuml")
app.include_router(merge_router, prefix="/api/merge")
app.include_router(unit_run_router, prefix="/api/casegen")
app.include_router(unit_report_router, prefix="/api/casegen")
app.include_router(integration_router, prefix="/api/casegen")
app.include_router(project_stage_router, prefix="/api")
app.include_router(stage_version_router, prefix="/api")
app.include_router(project_trace_router, prefix="/api")
app.include_router(platform_router, prefix="/api")
app.include_router(integration_report_router, prefix="/api/casegen")

SESSION_HEADER = "X-Session-ID"


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket 实时通信入口（per-session 隔离）"""
    session_id = websocket.query_params.get("session_id", "")
    if not session_id or not is_valid_session_id(session_id):
        await websocket.close(code=4000, reason="Missing or invalid session_id")
        return

    session = await session_store.get_or_create(session_id)
    ws_client_ip = resolve_client_ip(websocket)
    if ws_client_ip and not session.client_ip:
        session.client_ip = ws_client_ip

    await websocket.accept()
    session.ws_connections.append(websocket)

    try:
        while True:
            data = await websocket.receive_json()
            await _handle_ws_message(websocket, data, session)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if websocket in session.ws_connections:
            session.ws_connections.remove(websocket)
        session.ws_manager.discard_connection(websocket)


async def _handle_ws_message(websocket: WebSocket, data: dict, session):
    """处理客户端 WebSocket 消息"""
    msg_type = data.get("type", "")

    if msg_type == "confirm_response":
        session.ws_manager.handle_confirm_response(data)

    elif msg_type == "stop_execution":
        session._stop_requested = True
        executor = session.executor
        task = session.execution_task
        if executor:
            # 同步关闭 SSH 子进程 / 持久终端，让正在等待的命令立即返回
            executor.stop()
        if executor and task and not task.done():
            # 直接取消后台执行任务：不等待当前步骤 / 当前用例自然结束
            await session.ws_manager.send_log(
                "收到停止指令，正在强制停止执行...", "warning")
            task.cancel()
        elif task and not task.done():
            # 尚未创建执行器（如 SSH 连接中）：置停止标志，
            # 由 _run_execution 在连接完成后检查并立即收尾
            await session.ws_manager.send_log(
                "收到停止指令，执行将在启动后被中止", "warning")
        elif not task or task.done():
            await session.ws_manager.send_log(
                "当前没有正在执行的任务", "warning")


# 注入 session 到 API（替代原来的全局 app_state 注入）
@app.middleware("http")
async def inject_session_state(request, call_next):
    if request.url.path.startswith("/api/"):
        # 放行 CORS 预检请求（OPTIONS），否则浏览器发送自定义 header 时
        # preflight 不带 X-Session-ID 会被拦截，导致所有 API 调用失败
        if request.method == "OPTIONS":
            response = await call_next(request)
            return response
        # PlantUML 代理是纯反向代理，无 session 状态；<img src> 走不了自定义
        # header，必须放行。走的是硬编码上游（plantuml.com），无 SSRF 风险
        # seqdiag / classdiag 是 session-agnostic 的项目管理模块，无需 session
        if request.url.path.startswith("/api/seqdiag/") or \
                request.url.path.startswith("/api/classdiag/"):
            response = await call_next(request)
            return response
        if request.url.path.startswith("/api/plantuml/"):
            response = await call_next(request)
            return response
        # casegen 导出下载是静态文件服务，无需 session
        if request.url.path.startswith("/api/casegen/download/"):
            response = await call_next(request)
            return response
        # 单元测试产物 / lcov HTML 报告通过 <a> / window.open 打开，无法携带自定义 header
        if request.url.path.startswith("/api/casegen/unit-test/files/"):
            response = await call_next(request)
            return response
        # 单元 / 集成测试报告导出直接返回 xlsx 二进制流，单元 / 集成测试套件压缩包直接返回 zip，
        # 供脚本 / 外部工具下载，无需 session
        if request.url.path in (
            "/api/casegen/unit-report/export",
            "/api/casegen/unit-report/export-uncovered",
            "/api/casegen/unit-report/export-artifacts",
            "/api/casegen/integration-report/export",
            "/api/casegen/unit-test/archive",
            "/api/casegen/integration-test/archive",
        ):
            response = await call_next(request)
            return response
        # 集成测试套件生成与额外头文件扫描路径校验供脚本 / 外部工具直接调用，无需 session
        if request.url.path in (
            "/api/casegen/integration-test/generate-scaffold",
            "/api/casegen/integration-test/header-scan",
        ):
            response = await call_next(request)
            return response
        # 合并结果下载按 uuid token 定位文件，<a>/window.open 无法携带自定义 header
        if request.url.path.startswith("/api/merge/download/"):
            response = await call_next(request)
            return response
        session_id = request.headers.get(SESSION_HEADER, "")
        if not session_id or not is_valid_session_id(session_id):
            return JSONResponse(
                status_code=400,
                content={"detail": "Missing or invalid X-Session-ID header"},
            )
        session = await session_store.get_or_create(session_id)
        # 每次请求刷新前端 IP：图片目录按「前端 IP + 测试用例名称」隔离
        client_ip = resolve_client_ip(request)
        if client_ip:
            session.client_ip = client_ip
        request.state.session = session
    response = await call_next(request)
    return response


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
