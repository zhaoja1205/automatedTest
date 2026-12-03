"""重复步骤指令解析测试：「重复步骤1-3」等写法的范围识别。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.command_parser import CommandParser  # noqa: E402


def _parse_repeat(instruction: str):
    text = (
        "1. 执行命令：ls\n"
        "2. 执行命令：pwd\n"
        "3. 执行命令：echo hi\n"
        f"4. {instruction}"
    )
    steps = CommandParser.parse(text)
    assert steps[-1].kind == "repeat", instruction
    return steps[-1].command


def test_repeat_range_forms():
    for instruction, expected in (
        ("重复1-3", "1-3"),
        ("重复1-3步骤", "1-3"),
        ("重复第1~3步", "1-3"),
        ("重复第1-3步", "1-3"),
        ("重复1到3", "1-3"),
        ("重复步骤1-3", "1-3"),
        ("重复步骤1-3步骤", "1-3"),
        ("重复步骤2-4", "2-4"),
        ("重复步骤 2 - 4", "2-4"),
    ):
        assert _parse_repeat(instruction) == expected, instruction


def test_repeat_single_step_forms():
    for instruction in ("重复步骤1", "重复第1步", "重复1步骤", "重复第1"):
        assert _parse_repeat(instruction) == "1-1", instruction


def test_repeat_stream_instruction_still_recognized():
    steps = CommandParser.parse(
        "1. 执行命令：./nvsipl_camera -c cfg.json -m \"0x0001\"\n"
        "2. 输入 q\n"
        "3. 反复起流5次"
    )
    assert steps[-1].kind == "repeat_stream"
    assert steps[-1].command == "5"


def test_repeat_range_with_count_suffix():
    """「重复1-4步骤 10次」：N 次 = 总轮数，解析到 repeat_count。"""
    for instruction, expected_count in (
        ("重复1-4步骤 10次", 10),
        ("重复1-4 10次", 10),
        ("重复1-4步骤10次", 10),
        ("重复第1~4步 5次", 5),
        ("重复步骤1-4 3次", 3),
        ("重复步骤1 10次", 10),
        # 次数前带标点（逗号 / 顿号 / 冒号）
        ("重复1-4步骤，3次", 3),
        ("重复1-4，3次", 3),
        ("重复1-4步骤、3次", 3),
        ("重复第1~4步：5次", 5),
        ("重复步骤1，10次", 10),
    ):
        steps = CommandParser.parse(
            "1. 执行命令：ls\n"
            "2. 执行命令：pwd\n"
            "3. 执行命令：echo hi\n"
            "4. 执行命令：cat /tmp/log\n"
            f"5. {instruction}"
        )
        rep = steps[-1]
        assert rep.kind == "repeat", instruction
        assert rep.command in ("1-4", "1-1"), instruction
        assert rep.repeat_count == expected_count, instruction
    # 未写次数时保持旧行为（执行器按 2 轮处理）
    assert _parse_repeat_count("重复1-4步骤") == 0


def _parse_repeat_count(instruction: str) -> int:
    steps = CommandParser.parse(
        "1. 执行命令：ls\n"
        "2. 执行命令：pwd\n"
        "3. 执行命令：echo hi\n"
        "4. 执行命令：cat /tmp/log\n"
        f"5. {instruction}"
    )
    return steps[-1].repeat_count


def test_preview_shows_repeat_rounds():
    from types import SimpleNamespace

    from app.core.executor_adapter import ExecutorAdapter
    from app.core.test_case import TestCase

    adapter = ExecutorAdapter(
        None, None, workspace=SimpleNamespace(default_remote_path=""))
    case = TestCase(
        case_id="TC1",
        test_steps=(
            "1. 执行命令：ls\n"
            "2. 执行命令：pwd\n"
            "3. 执行命令：echo hi\n"
            "4. 执行命令：cat /tmp/log\n"
            "5. 重复1-4步骤 10次"
        ),
    )
    rows = adapter.preview_commands(case)["steps"]
    assert rows[-1]["kind"] == "repeat"
    assert "共执行 10 轮" in rows[-1]["notes"][-1]
