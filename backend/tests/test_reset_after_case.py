"""执行后复位：每条用例执行结束后按工作区配置的复位步骤执行一次复位。"""
import asyncio
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.executor_adapter import ExecutorAdapter  # noqa: E402
from app.core.test_case import TestCase as CaseModel  # noqa: E402
from app.core.test_case import WorkspaceConfig  # noqa: E402


class FakeWS:
    def __init__(self):
        self.progress = []
        self.logs = []
        self.completed = []

    async def send_progress(self, current, total, case_id, case_key="",
                            message="", wait_total=0.0, wait_remaining=0.0):
        self.progress.append({
            "current": current,
            "total": total,
            "case_id": case_id,
            "message": message,
            "wait_total": wait_total,
            "wait_remaining": wait_remaining,
        })

    async def send_log(self, message, level="info"):
        self.logs.append((level, message))

    async def send_case_complete(self, *args, **kwargs):
        self.completed.append((args, kwargs))


def _make_adapter(reset_enabled=True, reset_steps="1、执行命令：echo reset"):
    ws = FakeWS()
    workspace = WorkspaceConfig(
        default_remote_path="/work",
        reset_enabled=reset_enabled,
        reset_steps=reset_steps,
    )
    adapter = ExecutorAdapter(None, ws, workspace=workspace, log_dir="logs/test_reset")
    calls = []

    async def fake_execute_unified(case, steps, work_dir, is_fault_test=False,
                                   log_prefix=""):
        calls.append({
            "case_id": case.case_id,
            "steps": [s.command for s in steps],
            "kinds": [s.kind for s in steps],
            "work_dir": work_dir,
            "is_fault_test": is_fault_test,
            "log_prefix": log_prefix,
        })
        return [], 0, "", ""

    adapter._execute_unified = fake_execute_unified
    return adapter, ws, calls


def test_reset_disabled_does_nothing():
    adapter, ws, calls = _make_adapter(reset_enabled=False)
    asyncio.run(adapter._run_reset_after_case(CaseModel(case_id="TC1")))
    assert calls == []
    assert ws.logs == []


def test_reset_enabled_with_empty_steps_warns_once():
    adapter, ws, calls = _make_adapter(reset_enabled=True, reset_steps="  ")

    async def fake_execute_single(case):
        from app.core.test_case import TestResult
        return TestResult(case_id=case.case_id, status="Pass")

    adapter._execute_single = fake_execute_single
    asyncio.run(adapter.execute_all([CaseModel(case_id="TC1", selected=True)]))
    asyncio.run(adapter.execute_all([CaseModel(case_id="TC2", selected=True)]))
    warnings = [m for level, m in ws.logs if level == "warning" and "未配置复位步骤" in m]
    assert len(warnings) == 1
    assert calls == []


def test_reset_after_each_case_in_execute_all():
    adapter, ws, calls = _make_adapter(
        reset_enabled=True,
        reset_steps="1、终端A：echo reset\n2、等待1秒",
    )
    cases = [
        CaseModel(case_id="TC1", selected=True, test_steps="1、执行命令：echo hi"),
        CaseModel(case_id="TC2", selected=True, test_steps="1、执行命令：echo hi"),
        CaseModel(case_id="TC3", selected=False, test_steps="1、执行命令：echo hi"),
    ]

    async def fake_execute_single(case):
        from app.core.test_case import TestResult
        await adapter.ws.send_log(f"[{case.case_id}] 执行测试步骤...", "info")
        return TestResult(case_id=case.case_id, status="Pass")

    adapter._execute_single = fake_execute_single
    results = asyncio.run(adapter.execute_all(cases))
    assert [r.case_id for r in results] == ["TC1", "TC2"]

    # 未选中的 TC3 不执行，也不复位
    reset_calls = [c for c in calls if c["log_prefix"]]
    assert [c["case_id"] for c in reset_calls] == ["TC1 执行后复位", "TC2 执行后复位"]
    assert reset_calls[0]["steps"] == ["echo reset", "1"]
    assert reset_calls[0]["kinds"] == ["command", "wait"]
    assert reset_calls[0]["work_dir"] == "/work"
    assert reset_calls[0]["is_fault_test"] is True
    assert reset_calls[0]["log_prefix"] == "[TC1] 执行后复位"
    assert reset_calls[1]["log_prefix"] == "[TC2] 执行后复位"

    texts = [m for _, m in ws.logs]
    assert "[TC1] 执行后复位..." in texts
    assert "[TC2] 执行后复位..." in texts
    # 每条用例日志顺序：用例日志 → 用例完成 → 执行后复位
    assert texts.index("[TC1] 执行测试步骤...") < texts.index("[TC1] 执行后复位...")
    assert len(ws.completed) == 2


def test_reset_error_is_swallowed_and_logged():
    adapter, ws, _ = _make_adapter()

    async def broken_execute_unified(*args, **kwargs):
        raise RuntimeError("boom")

    adapter._execute_unified = broken_execute_unified
    asyncio.run(adapter._run_reset_after_case(CaseModel(case_id="TC1")))
    assert any("执行后复位失败" in m and "boom" in m for _, m in ws.logs)
    assert adapter._progress_phase == ""


def test_reset_skipped_when_stop_requested():
    adapter, ws, calls = _make_adapter()
    adapter._stop = True
    asyncio.run(adapter._run_reset_after_case(CaseModel(case_id="TC1")))
    assert calls == []
    assert ws.logs == []


def test_reset_progress_carries_phase_prefix():
    adapter, ws, _ = _make_adapter()
    adapter._progress_current = 1
    adapter._progress_total = 2
    adapter._progress_case_id = "TC1"
    adapter._progress_phase = "执行后复位 · "
    asyncio.run(adapter._send_progress("正在执行命令 (1/2)"))
    sent = [p for p in ws.progress if p["case_id"] == "TC1"]
    assert sent[-1]["message"] == "执行后复位 · 正在执行命令 (1/2)"


def test_workspace_config_reset_fields_default():
    config = WorkspaceConfig()
    assert config.reset_enabled is False
    assert config.reset_steps == ""
    dumped = config.model_dump()
    assert dumped["reset_enabled"] is False
    assert dumped["reset_steps"] == ""


def test_reset_steps_parse_like_case_steps():
    """复位步骤的解析与用例测试步骤一致：多终端、交互输入都能解析。"""
    from app.core.command_parser import CommandParser

    text = "1、终端A：./reset.sh\n2、终端B：echo done\n3、输入 gc 0"
    steps = CommandParser.parse(text, default_remote_path="/work")
    assert [s.kind for s in steps] == ["command", "command", "nvsipl_input"]
    assert steps[0].terminal == "终端A"
    assert steps[1].terminal == "终端B"
    assert steps[0].command == "./reset.sh"
    assert steps[2].command == "gc 0"
