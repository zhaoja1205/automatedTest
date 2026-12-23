"""测试步骤等待解析单测：「等待N秒」等等待说明的识别与挂载。"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.command_parser import CommandParser  # noqa: E402


def test_extract_wait_seconds_supports_chinese_and_english_units():
    assert CommandParser.extract_wait_seconds("等待2秒") == 2.0
    assert CommandParser.extract_wait_seconds("等待 3 秒钟") == 3.0
    assert CommandParser.extract_wait_seconds("延时1.5s") == 1.5
    assert CommandParser.extract_wait_seconds("wait 2s") == 2.0
    assert CommandParser.extract_wait_seconds("等待1分钟") == 60.0
    assert CommandParser.extract_wait_seconds("等待５秒") == 5.0  # 全角数字
    assert CommandParser.extract_wait_seconds("等待2秒\n等待3秒") == 5.0
    assert CommandParser.extract_wait_seconds("等待fps稳定") == 0.0
    assert CommandParser.extract_wait_seconds("") == 0.0


def test_extract_wait_seconds_supports_hours():
    assert CommandParser.extract_wait_seconds("等待1小时") == 3600.0
    assert CommandParser.extract_wait_seconds("等待1.5小时") == 5400.0
    assert CommandParser.extract_wait_seconds("等待2h") == 7200.0
    assert CommandParser.extract_wait_seconds("等待2hr") == 7200.0
    assert CommandParser.extract_wait_seconds("等待2 hours") == 7200.0
    assert CommandParser.extract_wait_seconds("等待2钟头") == 7200.0
    # 超长时间仍受上限保护（24 小时）
    assert CommandParser.extract_wait_seconds("等待100小时") == 86400.0
    # 交互输入步骤的「超时」同样支持小时
    _, _, timeout = CommandParser.extract_nvsipl_expect(
        "输入 gc 0，等待输出：Frame rate，超时2小时"
    )
    assert timeout == 7200.0


def test_extract_wait_seconds_supports_combined_durations():
    # 「等待1小时30分钟」这类组合时长按段累加
    assert CommandParser.extract_wait_seconds("等待1小时30分钟") == 5400.0
    assert CommandParser.extract_wait_seconds("等待 1 小时 30 分钟") == 5400.0
    assert CommandParser.extract_wait_seconds("等待1小时、30分钟") == 5400.0
    assert CommandParser.extract_wait_seconds("等待1h30m") == 5400.0
    assert CommandParser.extract_wait_seconds("wait 1h 30m") == 5400.0
    assert CommandParser.extract_wait_seconds("等待2分30秒") == 150.0
    assert CommandParser.extract_wait_seconds("等待1.5小时30分钟") == 7200.0
    # 超长时间仍受上限保护（24 小时）
    assert CommandParser.extract_wait_seconds("等待100小时30分钟") == 86400.0
    # 组合时长后跟说明文字时仍能提取，但不视为纯等待步骤
    assert CommandParser.extract_wait_seconds("等待30秒后查看输出") == 30.0
    assert not CommandParser.is_wait_only_step("等待30秒后查看输出")


def test_combined_duration_wait_step_and_command_tail():
    steps = CommandParser.parse("1. 等待1小时30分钟")
    assert steps[0].kind == "wait"
    assert steps[0].wait_seconds == 5400.0

    steps = CommandParser.parse(
        "1. 执行命令：./nvsipl_camera -c cfg -m 0 等待1小时30分钟"
    )
    assert steps[0].kind == "command"
    # 等待文本整段从命令里剔除，不残留「30分钟」
    assert steps[0].command == "./nvsipl_camera -c cfg -m 0"
    assert steps[0].wait_seconds == 5400.0


def test_timeout_supports_combined_duration():
    _, _, timeout = CommandParser.extract_nvsipl_expect(
        "输入 gc 0，等待输出：Frame rate，超时1小时30分钟"
    )
    assert timeout == 5400.0
    _, _, timeout = CommandParser.extract_nvsipl_expect(
        "输入 gc 0，等待输出：Frame rate，超时1分30秒"
    )
    assert timeout == 90.0


def test_wait_only_step_becomes_wait_kind():
    steps = CommandParser.parse("1. 等待3秒")
    assert len(steps) == 1
    assert steps[0].kind == "wait"
    assert steps[0].wait_seconds == 3.0


def test_command_step_keeps_wait_and_strips_wait_text_from_command():
    steps = CommandParser.parse("1. 执行命令：./nvsipl_camera -c cfg -m 0 等待2秒")
    assert len(steps) == 1
    assert steps[0].kind == "command"
    assert steps[0].command == "./nvsipl_camera -c cfg -m 0"
    assert steps[0].wait_seconds == 2.0


def test_skip_step_with_wait_text_still_gets_wait():
    steps = CommandParser.parse("1. 等待2秒后查看输出")
    assert len(steps) == 1
    assert steps[0].kind != "wait"
    assert steps[0].wait_seconds == 2.0


def test_wait_attached_to_last_step_of_multi_command_step():
    steps = CommandParser.parse(
        "1. 输入如下命令注入故障：\n"
        "sudo ./fault_simulation.sh -i 1 等待2秒\n"
        "sudo ./fault_simulation.sh -i 2\n"
        "2. 等待3秒"
    )
    assert [s.kind for s in steps] == ["command", "command", "wait"]
    assert [s.wait_seconds for s in steps] == [0.0, 2.0, 3.0]


def test_explicit_sleep_command_does_not_add_duplicate_wait():
    steps = CommandParser.parse("1. 执行命令：sleep 2 等待2秒")
    assert steps[0].kind == "command"
    assert steps[0].wait_seconds == 0.0


def test_ai_parsed_step_inherits_wait_seconds():
    text = "1. 观察输出 等待2秒"
    steps = CommandParser.parse(text)
    assert steps[0].kind == "skip"
    assert steps[0].wait_seconds == 2.0

    ai_steps = {"TC1": [{
        "step_num": steps[0].step_num,
        "kind": "command",
        "command": "ls -l",
        "confidence": 0.9,
        "description": "列目录",
    }]}
    replaced = CommandParser.apply_ai_parsed_steps(steps, ai_steps, "TC1")
    assert replaced[0].kind == "command"
    assert replaced[0].command == "ls -l"
    assert replaced[0].wait_seconds == 2.0


def test_wait_step_with_trailing_note_after_punctuation():
    """等待时长后跟标点分隔的补充说明（不含命令）仍识别为纯等待步骤。"""
    for text, seconds in [
        ("等待8小时，ss", 28800.0),
        ("等待8小时，观察日志", 28800.0),
        ("wait 2s, ss", 2.0),
    ]:
        assert CommandParser.is_wait_only_step(text), text
        assert CommandParser.extract_wait_seconds(text) == seconds
    steps = CommandParser.parse("1. 执行命令：ls\n2、等待8小时，ss")
    assert [s.kind for s in steps] == ["command", "wait"]
    assert steps[1].step_num == 2
    assert steps[1].wait_seconds == 28800.0
    assert steps[1].command == "28800"


def test_wait_step_trailing_command_not_treated_as_wait_only():
    """补充说明里含可执行命令时不算纯等待：命令照常解析并挂等待时长。"""
    assert not CommandParser.is_wait_only_step("等待2秒，执行命令：ls")
    steps = CommandParser.parse("1. 等待2秒，执行命令：ls")
    assert steps[0].kind == "command"
    assert steps[0].command == "ls"
    assert steps[0].wait_seconds == 2.0
