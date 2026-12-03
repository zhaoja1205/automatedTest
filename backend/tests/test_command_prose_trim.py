"""命令后同一行中文说明的截断测试。

背景：用例常把命令和说明写在同一行：
    ``输入命令：tail -f /var/log/syslog | grep nvsipl_camera，若本环境…``
此前规则解析会把「，若本环境…」整段当成命令参数下发，导致板端执行失败。
这里固定「引号外按中文标点/说明引导语截断、引号内中文保留」的规则。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.command_parser import CommandParser  # noqa: E402


def test_explanation_after_fullwidth_comma_is_trimmed():
    steps = CommandParser.parse(
        "1、在板端终端C下，输入命令：tail -f /var/log/syslog | grep nvsipl_camera，"
        "若本环境将nvsipl_camera/驱动日志转存到syslog，可持续观察Linux系统日志。"
    )
    assert len(steps) == 1
    assert steps[0].kind == "command"
    assert steps[0].terminal == "终端C"
    assert steps[0].command == "tail -f /var/log/syslog | grep nvsipl_camera"


def test_explanation_after_space_and_marker_is_trimmed():
    steps = CommandParser.parse(
        "1、终端C：tail -f /var/log/syslog | grep nvsipl_camera "
        "若本环境将日志转存到syslog"
    )
    assert steps[0].command == "tail -f /var/log/syslog | grep nvsipl_camera"
    steps = CommandParser.parse("1、执行命令：ls -l /tmp 查看目录内容")
    assert steps[0].command == "ls -l /tmp"


def test_explanation_after_ascii_comma_or_semicolon_is_trimmed():
    for text in (
        "1、输入命令：ls -l /tmp, 确认文件存在",
        "1、输入命令：ls -l /tmp,确认文件存在",
        "1、输入命令：ls -l /tmp; 确认文件存在",
    ):
        steps = CommandParser.parse(text)
        assert steps[0].command == "ls -l /tmp", text


def test_chinese_inside_quotes_is_kept():
    # 引号内的中文是命令参数，不能被当成说明截断
    steps = CommandParser.parse('1、执行命令：grep "故障" /var/log/app.log')
    assert steps[0].command == 'grep "故障" /var/log/app.log'
    steps = CommandParser.parse('1、执行命令：echo "开始，结束"')
    assert steps[0].command == 'echo "开始，结束"'


def test_ascii_comma_inside_parameter_is_kept():
    steps = CommandParser.parse("1、执行命令：python x.py --range=1,2")
    assert steps[0].command == "python x.py --range=1,2"


def test_multiline_commands_trim_explanation_per_line():
    steps = CommandParser.parse(
        "1、执行如下命令注入故障：\n"
        "sudo ./fault_simulation.sh -i 7，注入完成后确认\n"
        "sudo ./fault_simulation.sh -i 8，注入完成后确认"
    )
    assert [s.command for s in steps] == [
        "sudo ./fault_simulation.sh -i 7",
        "sudo ./fault_simulation.sh -i 8",
    ]


def test_ai_parsed_shell_command_trimmed_but_nvsipl_input_kept():
    steps = CommandParser.parse("1、执行一组操作")
    ai_results = {
        "case": [
            {
                "command": "tail -f /var/log/syslog | grep nvsipl_camera，若本环境…",
                "kind": "command",
                "confidence": 0.9,
                "step_num": 1,
            },
            {
                "command": "1500，1080，800",
                "kind": "nvsipl_input",
                "confidence": 0.9,
                "step_num": 1,
            },
        ]
    }
    out = CommandParser.apply_ai_parsed_steps(steps, ai_results, "case")
    commands = [s.command for s in out if s.kind in ("command", "nvsipl_input")]
    assert commands[0] == "tail -f /var/log/syslog | grep nvsipl_camera"
    assert commands[1] == "1500，1080，800"
