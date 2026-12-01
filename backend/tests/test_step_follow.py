"""显式前台跟随标记「前台跟随：命令」解析测试。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.command_parser import CommandParser  # noqa: E402


def _parse(text: str):
    return CommandParser.parse(text)


def test_follow_marker_variants():
    for instruction, expected_terminal, expected_cmd in (
        ("前台跟随：./monitor.sh", "终端A", "./monitor.sh"),
        ("前台跟随: watch -n 1 date", "终端A", "watch -n 1 date"),
        ("跟随输出：tail -f /tmp/a.log", "终端A", "tail -f /tmp/a.log"),
        ("FOLLOW: slog2info -W | grep nvsipl", "终端A",
         "slog2info -W | grep nvsipl"),
        ("终端C：前台跟随：./monitor.sh", "终端C", "./monitor.sh"),
        ("前台跟随：./monitor.sh，查看启动日志", "终端A", "./monitor.sh"),
    ):
        steps = _parse(f"1、{instruction}")
        assert len(steps) == 1, instruction
        step = steps[0]
        assert step.kind == "command", instruction
        assert step.command == expected_cmd, instruction
        assert step.terminal == expected_terminal, instruction
        assert step.force_follow is True, instruction


def test_follow_marker_without_command_is_skipped():
    steps = _parse("1、前台跟随：\n2、执行命令：echo hi")
    assert steps[0].kind == "skip"
    assert "前台跟随" in steps[0].description
    assert steps[1].kind == "command"
    assert steps[1].force_follow is False


def test_normal_command_is_not_forced_follow():
    steps = _parse(
        "1、执行命令：echo hi\n"
        "2、执行命令：tail -f /tmp/a.log"
    )
    assert steps[0].force_follow is False
    # tail -f 仍按原有正则自动识别，但不带显式标记
    assert steps[1].force_follow is False


def test_preview_notes_explicit_follow():
    from types import SimpleNamespace

    from app.core.executor_adapter import ExecutorAdapter
    from app.core.test_case import TestCase

    adapter = ExecutorAdapter(
        None, None, workspace=SimpleNamespace(default_remote_path=""))
    case = TestCase(
        case_id="TC1",
        test_steps="1、终端C：前台跟随：./monitor.sh",
    )
    rows = adapter.preview_commands(case)["steps"]
    assert rows[0]["kind"] == "command"
    assert rows[0]["command"] == "./monitor.sh"
    assert any("步骤显式标记" in note for note in rows[0]["notes"])
