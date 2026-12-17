"""执行等待倒计时：后端只推送总时长，前端本地递减。"""
import asyncio
import os
import sys
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.executor_adapter import ExecutorAdapter  # noqa: E402


class FakeWS:
    def __init__(self):
        self.progress = []
        self.logs = []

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


def _make_adapter():
    ws = FakeWS()
    adapter = ExecutorAdapter(None, ws)
    adapter._progress_current = 1
    adapter._progress_total = 1
    adapter._progress_case_id = "FT_001"
    return adapter, ws


def test_begin_wait_progress_sends_total_only_once():
    adapter, ws = _make_adapter()

    asyncio.run(adapter._begin_wait_progress(0.6, "正在等待步骤"))

    assert len(ws.progress) == 1, "等待开始只应推送一次，剩余时间由前端本地递减"
    first = ws.progress[0]
    assert first["message"] == "正在等待步骤"
    assert first["wait_total"] == 0.6
    assert first["wait_remaining"] == 0.6

    # 等待结束后清空倒计时字段
    asyncio.run(adapter._clear_wait_progress("正在等待步骤"))
    assert ws.progress[-1]["wait_total"] == 0
    assert ws.progress[-1]["wait_remaining"] == 0
    assert adapter._progress_wait_total == 0
    assert adapter._progress_wait_deadline == 0


def test_with_wait_countdown_does_not_push_per_second():
    adapter, ws = _make_adapter()

    async def _fast_result():
        await asyncio.sleep(0.2)
        return "output"

    result = asyncio.run(
        adapter._with_wait_countdown(_fast_result(), 5.0, "正在等待输出")
    )

    assert result == "output"
    # 只有开始 + 结束两条进度消息，不按秒推送
    assert len(ws.progress) == 2
    assert ws.progress[0]["wait_total"] == 5.0
    assert ws.progress[0]["wait_remaining"] == 5.0
    assert ws.progress[-1]["wait_total"] == 0
    assert ws.progress[-1]["wait_remaining"] == 0
    assert adapter._progress_wait_total == 0


def test_wait_step_delay_pushes_start_and_logs():
    adapter, ws = _make_adapter()
    case = SimpleNamespace(case_id="FT_001")
    step = SimpleNamespace(wait_seconds=0.5)

    asyncio.run(adapter._wait_step_delay(case, step))

    assert any("等待" in text for _, text in ws.logs)
    assert len(ws.progress) == 2
    assert ws.progress[0]["wait_total"] == 0.5
    assert ws.progress[0]["wait_remaining"] == 0.5
    assert ws.progress[-1]["wait_total"] == 0


def _ended_shell(label="终端A", exit_code=1):
    """前台程序已经结束（板端故障退出）的终端桩。"""
    from app.core.terminal_session import PersistentShell

    shell = PersistentShell(label, ssh=None)
    shell.busy = True
    shell._pending_marker = "__RC9__"
    shell._buf = '... \n__RC9__=1\n'
    return shell


def test_wait_step_delay_ends_early_when_foreground_exits():
    """板端前台程序在等待期间退出：不再空等满配置时长。"""
    import time as _time

    adapter, ws = _make_adapter()
    case = SimpleNamespace(case_id="FT_001")
    step = SimpleNamespace(wait_seconds=30.0, terminal="终端A")
    shell = _ended_shell()

    async def fake_wait_foreground_exit(timeout=15.0):
        return True, 1, "ERROR: sensor fault\n"

    shell.wait_foreground_exit = fake_wait_foreground_exit

    started = _time.monotonic()
    result = asyncio.run(adapter._wait_step_delay(case, step, shell=shell))
    elapsed = _time.monotonic() - started

    assert elapsed < 3.0, "前台程序已退出时应提前结束等待"
    assert result.exited_early is True
    assert result.exit_code == 1
    assert "sensor fault" in result.output
    assert shell.start_failed is True
    assert shell.pending_marker is None
    assert any("提前结束步骤等待" in text for _, text in ws.logs)
    # 倒计时字段在结束等待时清空
    assert ws.progress[-1]["wait_total"] == 0


def test_wait_step_delay_skips_when_foreground_ended_before_wait():
    """启动即失败（如路径写错）时直接跳过等待，不再空等。"""
    adapter, ws = _make_adapter()
    case = SimpleNamespace(case_id="FT_001")
    step = SimpleNamespace(wait_seconds=30.0)
    shell = _ended_shell(exit_code=127)

    asyncio.run(adapter._wait_step_delay(case, step, shell=shell,
                                         skip_if_ended=True))

    assert any("跳过步骤等待" in text for _, text in ws.logs)
    assert all(p["wait_total"] == 0 for p in ws.progress)


def test_wait_step_delay_keeps_waiting_when_program_alive():
    """前台程序仍在运行时按配置时长等待（不被误判为已结束）。"""
    from app.core.terminal_session import PersistentShell

    adapter, ws = _make_adapter()
    case = SimpleNamespace(case_id="FT_001")
    step = SimpleNamespace(wait_seconds=0.3)
    shell = PersistentShell("终端A", ssh=None)
    shell.busy = True
    shell._pending_marker = "__RC9__"
    shell._buf = "Enter 'gc' to dump frames\n"  # 没有退出码标记

    result = asyncio.run(adapter._wait_step_delay(case, step, shell=shell))

    assert result.exited_early is False
    assert ws.progress[0]["wait_total"] == 0.3
    assert ws.progress[-1]["wait_total"] == 0


def test_foreground_exited_ignores_old_marker_before_launch():
    """launch() 之前的缓冲内容里残留的同名标记不应被判为「已退出」。"""
    from app.core.terminal_session import PersistentShell

    shell = PersistentShell("终端A", ssh=None)
    shell._buf = "__RC9__=0\n"           # 历史输出
    shell._pending_marker_offset = len(shell._buf)
    shell._pending_marker = "__RC9__"
    shell.busy = True

    assert shell.foreground_exited() is False

    shell._buf += "still running...\n"
    assert shell.foreground_exited() is False

    shell._buf += "Segmentation fault\n__RC9__=139\n"
    assert shell.foreground_exited() is True
    assert shell.foreground_exit_code == 139


def test_pool_foreground_shells_lists_only_running_foreground():
    from app.core.terminal_session import PersistentShell, TerminalPool

    pool = TerminalPool(None)
    running = PersistentShell("终端A", ssh=None)
    running.busy = True
    running._pending_marker = "__RC1__"
    idle = PersistentShell("终端B", ssh=None)
    pool._shells = {"终端A": running, "终端B": idle}

    shells = ExecutorAdapter._pool_foreground_shells(pool)

    assert shells == [running]


def test_live_snapshot_computes_remaining_from_deadline():
    adapter, ws = _make_adapter()

    async def _begin_then_snapshot():
        await adapter._begin_wait_progress(10.0, "正在等待")
        return adapter.live_terminal_snapshot()["progress"]

    progress = asyncio.run(_begin_then_snapshot())

    assert progress["wait_total"] == 10.0
    assert 0 < progress["wait_remaining"] <= 10.0
