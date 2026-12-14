"""前台程序占用终端时的命令等待逻辑测试。

背景：``export CAM_ROTATE_CFG_PATH=...`` 之类普通命令步骤若在
nvsipl_camera 仍运行时下发，会被前台程序当成交互输入吞掉，shell 不会
执行命令，``__RCn__`` 标记也不会回显，执行器只能等满 60 秒超时。
"""
import asyncio
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.executor_adapter import ExecutorAdapter  # noqa: E402
from app.core.terminal_session import PersistentShell, _clean_echo  # noqa: E402


class _Step:
    def __init__(self, wait_seconds: float = 0.0):
        self.wait_seconds = wait_seconds


def test_foreground_exit_timeout_defaults_and_annotation():
    assert ExecutorAdapter._foreground_exit_timeout(_Step()) == 15.0
    assert ExecutorAdapter._foreground_exit_timeout(_Step(30.0)) == 45.0


def test_clean_echo_strips_marker_when_escape_prefixed():
    """无标准输出的命令：bash 的 ESC[?2004l 会粘在标记行行首。

    PTY 原始字节形如 ``cmd; echo "__RC6__=$?"\\r\\n\\x1b[?2004l\\r__RC6__=0``，
    若先按整行匹配再剥控制序列，标记会漏进执行日志。
    """
    raw = (
        'sudo -n i2ctransfer -y -f 9 w3@0x27 0x04 0x83 0x01'
        '; echo "__RC6__=$?"\r\n'
        '\x1b[?2004l\r__RC6__=0\r\n'
        '\x1b[?2004hnvidia@drive-device:~/yxy$ '
    )
    cleaned = _clean_echo(raw, "__RC6__")
    assert "__RC6__" not in cleaned
    assert "echo" not in cleaned
    assert "i2ctransfer" in cleaned


def test_clean_echo_strips_marker_with_command_output():
    """有标准输出时 ESC[?2004l 粘在输出行，标记行本身干净。"""
    raw = (
        'sudo -n i2ctransfer -y -f 9 w2@0x27 0x00 0x1a r1'
        '; echo "__RC7__=$?"\r\n'
        '\x1b[?2004l\r0x13\r\n'
        '__RC7__=0\r\n'
        '\x1b[?2004hnvidia@drive-device:~/yxy$ '
    )
    cleaned = _clean_echo(raw, "__RC7__")
    assert "__RC7__" not in cleaned
    assert "0x13" in cleaned


def test_clean_echo_strips_marker_glued_to_prompt():
    """标记与提示符粘在同一行时仍要被剔除。"""
    raw = 'cmd; echo "__RC8__=$?"\r\n__RC8__=0nvidia@drive-device:~/yxy$ '
    cleaned = _clean_echo(raw, "__RC8__")
    assert "__RC8__" not in cleaned
    assert "nvidia@drive-device" in cleaned


def test_wait_foreground_exit_reclaims_marker():
    shell = PersistentShell("终端A", ssh=None)
    shell.busy = True
    shell._pending_marker = "__RC9__"

    async def fake_read_until(pattern=None, timeout=10.0, quiet=None):
        return "SUCCESS\n__RC9__=0\n"

    shell.read_until = fake_read_until  # type: ignore[assignment]
    exited, exit_code, output = asyncio.run(
        shell.wait_foreground_exit(timeout=1.0))

    assert exited is True
    assert exit_code == 0
    assert shell.busy is False
    assert shell.pending_marker is None
    # 标记行从回显里剔除，其余输出保留
    assert "__RC9__" not in output
    assert "SUCCESS" in output


def test_wait_foreground_exit_keeps_running_state_on_timeout():
    shell = PersistentShell("终端A", ssh=None)
    shell.busy = True
    shell._pending_marker = "__RC9__"

    async def fake_read_until(pattern=None, timeout=10.0, quiet=None):
        return "Enter 'q' to quit the application\n"

    shell.read_until = fake_read_until  # type: ignore[assignment]
    exited, exit_code, _ = asyncio.run(
        shell.wait_foreground_exit(timeout=1.0))

    assert exited is False
    assert exit_code == -1
    # 仍在运行：保留 busy / 挂起标记，后续交互输入仍能识别
    assert shell.busy is True
    assert shell.pending_marker == "__RC9__"
