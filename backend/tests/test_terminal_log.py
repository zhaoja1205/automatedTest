"""按终端日志格式：解析 / 拼接 / 读取。"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.terminal_log import (  # noqa: E402
    cap_log_lines,
    cap_remark_log_lines,
    format_terminal_log,
    parse_terminal_log,
    read_terminal_logs,
    strip_ansi_sequences,
)


def test_cap_log_lines_keeps_tail():
    text = "\n".join("line %d" % i for i in range(1, 11))
    kept, dropped = cap_log_lines(text, 3)
    assert kept == "line 8\nline 9\nline 10"
    assert dropped == 7


def test_cap_log_lines_zero_means_unlimited():
    text = "a\nb\nc"
    assert cap_log_lines(text, 0) == (text, 0)
    assert cap_log_lines(text, 10) == (text, 0)


def test_cap_log_lines_ignores_trailing_blank_lines():
    text = "a\nb\n\n\n"
    assert cap_log_lines(text, 2) == ("a\nb", 0)


def test_cap_remark_log_lines_shares_budget_across_terminals():
    """多终端时按终端均分行数，每个终端标题都保留。"""
    multi = format_terminal_log([
        ("终端A", "\n".join("A%d" % i for i in range(10))),
        ("终端B", "\n".join("B%d" % i for i in range(10))),
    ])
    kept, dropped = cap_remark_log_lines(multi, 10)
    assert dropped == 10
    sections = parse_terminal_log(kept)
    assert [label for label, _ in sections] == ["终端A", "终端B"]
    for _label, body in sections:
        assert len(body.split("\n")) == 5
    assert "A9" in kept and "B9" in kept


def test_cap_remark_log_lines_falls_back_to_single_tail():
    text = "\n".join("line %d" % i for i in range(1, 11))
    kept, dropped = cap_remark_log_lines(text, 4)
    assert kept == "line 7\nline 8\nline 9\nline 10"
    assert dropped == 6


def test_parse_ignores_long_equal_separators():
    """日志中的 ``================`` 分隔线不能当作终端标题。"""
    text = (
        "===== 终端A =====\n"
        "line1\n"
        "========================================\n"
        "line2\n"
    )
    sections = parse_terminal_log(text)
    assert sections == [("终端A", "line1\n========================================\nline2")]


def test_parse_ignores_system_section_titles():
    """系统分区标题（完整执行日志 / 板端系统日志）不是终端。"""
    text = (
        "===== 完整执行日志 =====\ncmd\n"
        "===== 板端系统日志 (journalctl) =====\nsys\n"
    )
    assert parse_terminal_log(text) == []


def test_strip_bracketed_paste_control_sequences():
    """bash 提示符的 ESC[?2004h/l（括号粘贴模式）不应出现在日志里。"""
    raw = "\x1b[?2004lhint\x1b[?2004h\n\x1b[32mok\x1b[0m"
    assert strip_ansi_sequences(raw) == "hint\nok"

    # 早期日志里 ESC 已被丢掉，只剩 ``[?2004l``，也要能清理
    assert strip_ansi_sequences("[?2004l用户@主机:~$ [?2004h") == "用户@主机:~$ "

    sections = parse_terminal_log("===== 终端A =====\n" + raw)
    assert sections == [("终端A", "hint\nok")]


def test_format_roundtrip():
    sections = [("终端A", "a1\na2"), ("终端B", "b1")]
    text = format_terminal_log(sections)
    assert text == "===== 终端A =====\na1\na2\n\n===== 终端B =====\nb1"
    assert parse_terminal_log(text) == sections


def test_read_terminal_logs_prefers_manifest(tmp_path):
    log_file = tmp_path / "FT_001.log"
    log_file.write_text("aggregate", encoding="utf-8")
    base = os.path.splitext(str(log_file))[0]
    a = tmp_path / "a.term.log"
    b = tmp_path / "b.term.log"
    a.write_text("===== 终端A =====\na\n", encoding="utf-8")
    b.write_text("===== 终端B =====\nb\n", encoding="utf-8")
    manifest = f"{base}.terminals.json"
    with open(manifest, "w", encoding="utf-8") as f:
        json.dump({"terminals": [
            {"label": "终端A", "file": str(a)},
            {"label": "终端B", "file": str(b)},
        ]}, f, ensure_ascii=False)

    assert read_terminal_logs(str(log_file)) == [
        ("终端A", "===== 终端A =====\na\n"),
        ("终端B", "===== 终端B =====\nb\n"),
    ]
