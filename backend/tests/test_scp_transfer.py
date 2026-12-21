"""SCP/SFTP 传输命令构建与下载路径单测（含跳板机模式）。"""
import errno
import os
import shutil
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from app.core.ssh_manager import SSHManager  # noqa: E402
from app.core.test_case import SSHConfig  # noqa: E402


def _make_local_file(content: str = "x") -> str:
    fd, path = tempfile.mkstemp(prefix="scp_test_")
    with os.fdopen(fd, "w") as f:
        f.write(content)
    return path


def _jump_config() -> SSHConfig:
    return SSHConfig(
        login_mode="jump", host="10.0.0.5", port=22,
        username="root", password="board_pwd",
        jump_host="10.0.0.9", jump_port=2222,
        jump_username="ops", jump_password="jump_pwd",
    )


def test_direct_scp_uses_askpass():
    manager = SSHManager(SSHConfig(host="10.0.0.5", username="root", password="pwd"))
    cmd, env, cleanup = manager.build_scp_command("/tmp/a.yuv", "root@10.0.0.5:/tmp/b.yuv")

    assert cmd[0] == "scp"
    assert "-P" in cmd and "22" in cmd
    assert "ProxyCommand" not in " ".join(cmd)
    askpass = env["SSH_ASKPASS"]
    assert os.path.exists(askpass)
    cleanup()
    assert not os.path.exists(askpass)


def test_jump_scp_goes_through_proxycommand(monkeypatch):
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: True))
    manager = SSHManager(_jump_config())
    cmd, env, cleanup = manager.build_scp_command(
        "/tmp/a.yuv", "root@10.0.0.5:/tmp/b.yuv", recursive=True)

    assert cmd[:3] == ["sshpass", "-p", "board_pwd"]
    assert "scp" in cmd and "-r" in cmd
    proxy = [c for c in cmd if c.startswith("ProxyCommand=")]
    assert proxy, "跳板机模式必须携带 ProxyCommand"
    assert "sshpass -p jump_pwd ssh -W %h:%p" in proxy[0]
    assert "-p 2222 ops@10.0.0.9" in proxy[0]
    assert "SSH_ASKPASS" not in env


def test_jump_scp_requires_sshpass(monkeypatch):
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: False))
    manager = SSHManager(_jump_config())
    try:
        manager.build_scp_command("/tmp/a.yuv", "root@10.0.0.5:/tmp/b.yuv")
    except RuntimeError as exc:
        assert "sshpass" in str(exc)
    else:
        raise AssertionError("缺少 sshpass 时应抛 RuntimeError")


class _FakeChannel:
    def settimeout(self, timeout):
        pass


class _FakeSFTP:
    def __init__(self):
        self.get_calls = []
        self.put_calls = []
        self.dirs = set()
        self.closed = False

    def get_channel(self):
        return _FakeChannel()

    def get(self, remote, local):
        self.get_calls.append((remote, local))

    def put(self, local, remote):
        self.put_calls.append((local, remote))

    def stat(self, path):
        if path not in self.dirs:
            raise IOError(f"no such file: {path}")

    def mkdir(self, path):
        self.dirs.add(path)

    def close(self):
        self.closed = True


class _FakeClient:
    def __init__(self):
        self.sftp = _FakeSFTP()

    def open_sftp(self):
        return self.sftp


def test_download_file_prefers_sftp():
    """跳板机/直连均可复用已建立连接走 SFTP，避免依赖 sshpass。"""
    manager = SSHManager(_jump_config())
    manager.client = _FakeClient()
    manager.download_file("/data/a.yuv", "/tmp/a.yuv")

    assert manager.client.sftp.get_calls == [("/data/a.yuv", "/tmp/a.yuv")]
    assert manager.client.sftp.closed


def test_upload_file_prefers_sftp_without_sshpass(monkeypatch):
    """跳板机模式上传优先复用 SFTP，缺少 sshpass 也能成功。"""
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: False))
    manager = SSHManager(_jump_config())
    manager.client = _FakeClient()
    local = _make_local_file()
    try:
        manager.upload_file(local, "/data/a.yuv")

        assert manager.client.sftp.put_calls == [(local, "/data/a.yuv")]
        assert manager.client.sftp.closed
    finally:
        os.remove(local)


def test_upload_missing_local_file_raises_clear_error(monkeypatch):
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: False))
    manager = SSHManager(_jump_config())
    manager.client = _FakeClient()

    try:
        manager.upload_file("/no/such/local/file.bin", "/data/a.bin")
    except RuntimeError as exc:
        assert "本地路径不存在" in str(exc)
    else:
        raise AssertionError("本地文件不存在时应抛 RuntimeError")


def test_upload_directory_recursive_uses_sftp(monkeypatch):
    """目录递归上传走 SFTP：自动创建板端子目录并逐个 put。"""
    import shutil
    import tempfile

    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: False))
    manager = SSHManager(_jump_config())
    manager.client = _FakeClient()

    local_dir = tempfile.mkdtemp(prefix="upload_dir_")
    try:
        with open(os.path.join(local_dir, "a.txt"), "w") as f:
            f.write("a")
        os.makedirs(os.path.join(local_dir, "sub"))
        with open(os.path.join(local_dir, "sub", "b.txt"), "w") as f:
            f.write("b")

        manager.upload_file(local_dir, "/data/pkg", recursive=True)

        sftp = manager.client.sftp
        assert "/data/pkg" in sftp.dirs
        assert "/data/pkg/sub" in sftp.dirs
        puts = {os.path.basename(local): remote for local, remote in sftp.put_calls}
        assert "/data/pkg/a.txt" in puts.values()
        assert "/data/pkg/sub/b.txt" in puts.values()
        assert sftp.closed
    finally:
        shutil.rmtree(local_dir, ignore_errors=True)


def test_upload_file_falls_back_to_scp(monkeypatch):
    """无 Paramiko 连接（OpenSSH 回退）时走 scp，并带上跳板机参数。"""
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: True))
    manager = SSHManager(_jump_config())

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    local = _make_local_file()
    try:
        manager.upload_file(local, "/data/a.yuv")
    finally:
        os.remove(local)

    cmd = captured["cmd"]
    assert cmd[0] == "sshpass"
    assert any(c.startswith("ProxyCommand=") for c in cmd)
    assert "root@10.0.0.5:/data/a.yuv" in cmd


def test_upload_file_falls_back_when_sftp_fails(monkeypatch):
    """SFTP 子系统不可用时回退 scp；错误信息保留 SFTP 原因。"""
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: True))
    manager = SSHManager(_jump_config())

    class _BrokenSFTP(_FakeSFTP):
        def put(self, local, remote):
            raise IOError("sftp-server not enabled")

    broken = _BrokenSFTP()
    manager.client = type("_BrokenClient", (), {"open_sftp": lambda self: broken})()

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    local = _make_local_file()
    try:
        manager.upload_file(local, "/data/a.yuv")
    finally:
        os.remove(local)

    assert captured["cmd"][0] == "sshpass"
    assert broken.closed


def test_upload_sftp_write_failure_does_not_fallback_to_scp(monkeypatch):
    """SFTP 已建立但板端拒绝写入时，直接上报真实原因，不再回退 scp。

    跳板机模式下 scp 回退依赖 sshpass；以前会抛「请安装 sshpass」，
    把真正的写入失败（目标目录无写权限，SFTP 返回 Failure）掩盖掉。
    """
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: False))
    manager = SSHManager(_jump_config())

    class _DeniedSFTP(_FakeSFTP):
        def put(self, local, remote):
            raise IOError(errno.EACCES, "Failure")

    denied = _DeniedSFTP()
    manager.client = type("_DeniedClient", (), {"open_sftp": lambda self: denied})()

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))

    local = _make_local_file()
    try:
        manager.upload_file(local, "/usr/lib/nvsipl_drv/libnvsipl.so")
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("SFTP 写入失败时应抛 RuntimeError")
    finally:
        os.remove(local)

    assert "sshpass" not in message
    assert "sudo 中转" in message
    assert "/usr/lib/nvsipl_drv/libnvsipl.so" in message
    assert "Failure" in message
    assert calls == [], "SFTP 权限失败不应回退 scp"
    assert denied.closed


def test_upload_sftp_mkdir_failure_reports_remote_dir(monkeypatch):
    """递归上传时板端创建目录被拒：上报失败的远端目录，不回退 scp。"""
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: True))
    manager = SSHManager(_jump_config())

    class _DeniedMkdir(_FakeSFTP):
        def stat(self, path):
            raise IOError(errno.ENOENT, "No such file")

        def mkdir(self, path):
            raise IOError(errno.EACCES, "Permission denied")

    denied = _DeniedMkdir()
    manager.client = type("_DeniedClient", (), {"open_sftp": lambda self: denied})()

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))

    local_dir = tempfile.mkdtemp(prefix="upload_denied_")
    try:
        with open(os.path.join(local_dir, "a.txt"), "w") as f:
            f.write("a")
        manager.upload_file(local_dir, "/opt/app", recursive=True)
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("板端创建目录被拒时应抛 RuntimeError")
    finally:
        shutil.rmtree(local_dir, ignore_errors=True)

    assert "sshpass" not in message
    assert "sudo 中转" in message
    assert "Permission denied" in message
    assert calls == []


def test_download_sftp_remote_error_does_not_fallback_to_scp(monkeypatch):
    """下载时 SFTP 远端文件操作失败（如无读权限），直接上报原因。"""
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: False))
    manager = SSHManager(_jump_config())

    class _DeniedGet(_FakeSFTP):
        def get(self, remote, local):
            raise IOError(errno.EACCES, "Permission denied")

    denied = _DeniedGet()
    manager.client = type("_DeniedClient", (), {"open_sftp": lambda self: denied})()

    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))

    try:
        manager.download_file("/root/secret.log", "/tmp/secret.log")
    except RuntimeError as exc:
        message = str(exc)
    else:
        raise AssertionError("SFTP 下载失败时应抛 RuntimeError")

    assert "sshpass" not in message
    assert "/root/secret.log" in message
    assert "Permission denied" in message
    assert calls == []
    assert denied.closed


def test_download_file_falls_back_to_scp(monkeypatch):
    """无 Paramiko 连接（OpenSSH 回退）时走 scp，并带上跳板机参数。"""
    monkeypatch.setattr(SSHManager, "_has_sshpass", staticmethod(lambda: True))
    manager = SSHManager(_jump_config())

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    manager.download_file("/data/a.yuv", "/tmp/a.yuv")

    cmd = captured["cmd"]
    assert cmd[0] == "sshpass"
    assert any(c.startswith("ProxyCommand=") for c in cmd)


if __name__ == "__main__":
    # 无 pytest 环境下的最小 monkeypatch 替身（支持 monkeypatch.setattr）
    class _MonkeyPatch:
        def __init__(self):
            self._undo = []

        def setattr(self, target, name, value):
            if isinstance(target, type):
                old = target.__dict__.get(name, _MISSING)
            else:
                old = getattr(target, name, _MISSING)
            setattr(target, name, value)
            self._undo.append((target, name, old))

        def undo(self):
            for target, name, old in reversed(self._undo):
                if old is _MISSING:
                    delattr(target, name)
                else:
                    setattr(target, name, old)
            self._undo.clear()

    _MISSING = object()
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            mp = _MonkeyPatch()
            try:
                if fn.__code__.co_argcount:
                    fn(mp)
                else:
                    fn()
                print(f"{name}: PASS")
            finally:
                mp.undo()
