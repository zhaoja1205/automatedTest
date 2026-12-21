"""
SSH 管理器。

默认优先使用 Paramiko；若目标设备仅提供 Paramiko 3.4.0 不支持的
AES-GCM cipher，则自动回退到系统 OpenSSH。

v3.1.1: 新增 SystemSSHChannel，让 system SSH 回退模式也支持 PTY
交互通道（open_interactive_channel / open_shell_channel），覆盖
Linux 板端 cipher 不兼容场景。
"""
import errno
import os
import posixpath
import select
import shlex
import shutil
import subprocess
import tempfile
from typing import Callable

import paramiko
from app.core.test_case import SSHConfig


def _noop():
    """空清理函数（跳板机模式无临时 askpass 文件）。"""


class _SftpOpError(Exception):
    """SFTP 文件操作失败，保留远端路径与原始异常，便于分类判断与报错。"""

    def __init__(self, remote_path: str, cause: Exception):
        text = str(cause) or cause.__class__.__name__
        super().__init__(text)
        self.remote_path = remote_path
        self.cause = cause


# 属于传输通道故障（而非远端文件操作失败）的 errno：出现时仍应回退 scp。
_SFTP_TRANSPORT_ERRNOS = {
    errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED, errno.ESHUTDOWN,
    errno.ENOTCONN, errno.ETIMEDOUT, errno.EBADF,
}

# 板端 SFTP 子系统未启用/不支持的常见错误文本：出现时回退 scp。
_SFTP_SUBSYSTEM_HINTS = (
    "subsystem", "sftp-server", "not enabled", "not supported",
    "unsupported", "not implemented", "eof during negotiation",
    "channel closed",
)


class SystemSSHChannel:
    """基于 system ssh (ssh -tt + Popen) 的交互通道包装。

    模拟 Paramiko channel 的 4 个核心方法：send / recv / recv_ready / close，
    使 executor_adapter 中的 PTY 交互逻辑无需区分底层实现。

    原理：
    - ssh -tt 强制分配远程 PTY
    - stdin=PIPE  → send() 写入
    - stdout=PIPE → recv() / recv_ready() 读取（stderr 合并到 stdout）
    - bufsize=0   → 不缓冲，select 可即时感知数据
    """

    def __init__(self, proc: subprocess.Popen, askpass_cleanup=None):
        self._proc = proc
        self._cleanup = askpass_cleanup
        self._closed = False

    def send(self, data) -> int:
        """向远程 PTY 发送数据（兼容 str 和 bytes）。"""
        if self._closed:
            raise OSError("Channel is closed")
        if self._proc.poll() is not None:
            raise OSError("Channel is closed (process exited)")
        if isinstance(data, str):
            data = data.encode("utf-8")
        self._proc.stdin.write(data)
        self._proc.stdin.flush()
        return len(data)

    def recv(self, nbytes: int = 65536) -> bytes:
        """非阻塞读取远程 PTY 输出。无数据时返回 b""。"""
        if self._closed:
            return b""
        try:
            rlist, _, _ = select.select([self._proc.stdout], [], [], 0.1)
        except (ValueError, OSError):
            return b""
        if rlist:
            try:
                return os.read(self._proc.stdout.fileno(), nbytes)
            except (OSError, ValueError):
                return b""
        return b""

    def recv_ready(self) -> bool:
        """检查是否有数据可读（非阻塞）。"""
        if self._closed:
            return False
        try:
            rlist, _, _ = select.select([self._proc.stdout], [], [], 0)
            return bool(rlist)
        except (ValueError, OSError):
            return False

    def close(self):
        """关闭通道：关 stdin → terminate → kill → 清理 askpass 临时文件。"""
        if self._closed:
            return
        self._closed = True
        # 关闭 stdin 让远程 shell 收到 EOF
        try:
            self._proc.stdin.close()
        except Exception:
            pass
        # 等待进程退出
        try:
            self._proc.terminate()
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                import signal
                os.killpg(os.getpgid(self._proc.pid), signal.SIGKILL)
            except (ProcessLookupError, OSError):
                try:
                    self._proc.kill()
                except Exception:
                    pass
        except Exception:
            pass
        # 关闭 stdout
        try:
            self._proc.stdout.close()
        except Exception:
            pass
        # 清理 askpass 临时文件
        if self._cleanup:
            try:
                self._cleanup()
            except Exception:
                pass


class SSHManager:
    def __init__(self, config: SSHConfig):
        self.config = config
        self.client = None
        self.jump_client = None
        self.use_system_ssh = False
        self.last_error = ""
        self._current_process = None  # 追踪 system ssh 子进程，支持 abort
        self._pty_channels: list[SystemSSHChannel] = []  # 追踪 PTY 通道，abort 时全部关闭

    @staticmethod
    def _has_sshpass() -> bool:
        """检查系统是否安装了 sshpass。"""
        return shutil.which("sshpass") is not None

    def _build_jump_proxycommand(self) -> str:
        """构建跳板机 ProxyCommand 字符串（内层 sshpass 提供跳板机密码）。

        ProxyCommand: sshpass -p jump_pwd ssh -W %h:%p jump_user@jump_host
        """
        return (
            f"sshpass -p {shlex.quote(self.config.jump_password)} "
            f"ssh -W %h:%p "
            f"-o StrictHostKeyChecking=no "
            f"-o UserKnownHostsFile=/dev/null "
            f"-o PreferredAuthentications=password "
            f"-o PubkeyAuthentication=no "
            f"-p {self.config.jump_port} "
            f"{self.config.jump_username}@{self.config.jump_host}"
        )

    def _build_ssh_base_command(self, force_tty: bool = False) -> list[str]:
        """构建 ssh 基础命令。

        跳板机模式使用 ProxyCommand + sshpass 实现双密码传递：
        - 内层 sshpass: 提供跳板机密码给 ProxyCommand 中的 ssh
        - 外层 sshpass: 提供目标板端密码给最终 ssh（由调用方包裹）
        """
        cmd = [
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "PreferredAuthentications=password",
            "-o", "PubkeyAuthentication=no",
            "-o", "NumberOfPasswordPrompts=1",
            "-o", f"ConnectTimeout={self.config.timeout}",
        ]
        if force_tty:
            cmd.append("-tt")

        if self.config.login_mode == "jump":
            cmd.extend(["-o", f"ProxyCommand={self._build_jump_proxycommand()}"])

        cmd.extend([
            "-p", str(self.config.port),
            f"{self.config.username}@{self.config.host}",
        ])
        return cmd

    def build_scp_command(self, source: str, destination: str,
                          recursive: bool = False,
                          extra_args: list[str] | None = None) -> tuple[list[str], dict, Callable[[], None]]:
        """构建本地 ↔ 板端的 scp 命令，返回 ``(cmd, env, cleanup)``。

        跳板机模式下板端无法从 PC 直连，必须使用与 SSH 会话一致的
        ProxyCommand 穿越跳板机，否则 SCP 会退化为直连并失败。

        - 直连模式：SSH_ASKPASS 提供板端密码
        - 跳板机模式：外层 sshpass 提供板端密码，
          ProxyCommand 内层 sshpass 提供跳板机密码

        调用方负责执行 ``cmd``，并在结束后调用 ``cleanup()`` 清理临时文件。
        """
        if self.config.login_mode == "jump" and not self._has_sshpass():
            raise RuntimeError(
                "跳板机模式的文件传输需要 sshpass 工具，"
                "请安装：sudo apt install sshpass"
            )

        cmd = [
            "scp",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "PreferredAuthentications=password",
            "-o", "PubkeyAuthentication=no",
            "-o", "NumberOfPasswordPrompts=1",
            "-o", f"ConnectTimeout={self.config.timeout}",
        ]
        if recursive:
            cmd.append("-r")
        if self.config.login_mode == "jump":
            cmd.extend(["-o", f"ProxyCommand={self._build_jump_proxycommand()}"])
        if extra_args:
            cmd.extend(extra_args)
        cmd.extend([
            "-P", str(self.config.port),
            source,
            destination,
        ])

        env = os.environ.copy()
        env.setdefault("LC_ALL", "C.UTF-8")

        if self.config.login_mode == "jump":
            # 跳板机模式：sshpass -p target_pwd 包裹整个 scp 命令
            return ["sshpass", "-p", self.config.password] + cmd, env, _noop

        # 直连模式：SSH_ASKPASS 传递板端密码
        askpass_dir = tempfile.mkdtemp(prefix="scp_askpass_")
        askpass_path = os.path.join(askpass_dir, "askpass.sh")
        with open(askpass_path, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
            f.write(f"echo {shlex.quote(self.config.password)}\n")
        os.chmod(askpass_path, 0o700)
        env["DISPLAY"] = env.get("DISPLAY", ":999")
        env["SSH_ASKPASS"] = askpass_path
        env["SSH_ASKPASS_REQUIRE"] = "force"

        def cleanup():
            try:
                os.remove(askpass_path)
            except Exception:
                pass
            try:
                os.rmdir(askpass_dir)
            except Exception:
                pass

        return cmd, env, cleanup

    @staticmethod
    def _sftp_mkdirs(sftp, remote_dir: str) -> None:
        """在板端递归创建目录（已存在则忽略）。

        创建失败时抛出 ``_SftpOpError``，附带失败的远端路径。
        """
        if not remote_dir or remote_dir == "/":
            return
        parts = [p for p in remote_dir.split("/") if p]
        cur = "/" if remote_dir.startswith("/") else ""
        for part in parts:
            cur = posixpath.join(cur, part)
            try:
                sftp.stat(cur)
            except IOError:
                try:
                    sftp.mkdir(cur)
                except IOError as e:
                    raise _SftpOpError(cur, e) from e

    def _sftp_upload(self, sftp, local_path: str, remote_path: str,
                     recursive: bool) -> None:
        """通过已建立的 SFTP 通道上传文件或目录。

        远端写入失败抛 ``_SftpOpError``（带远端路径与原始异常），
        使调用方能够区分"板端未启用 SFTP 子系统"与"目标路径不可写"。
        """
        if not os.path.isdir(local_path):
            try:
                sftp.put(local_path, remote_path)
            except IOError as e:
                raise _SftpOpError(remote_path, e) from e
            return

        if not recursive:
            raise RuntimeError(
                f"本地路径是目录，未启用递归上传: {local_path}")

        base = os.path.normpath(local_path)
        self._sftp_mkdirs(sftp, remote_path)
        for dirpath, _dirnames, filenames in os.walk(base):
            rel = os.path.relpath(dirpath, base)
            remote_dir = remote_path if rel == "." else posixpath.join(
                remote_path, rel.replace(os.sep, "/"))
            if rel != ".":
                self._sftp_mkdirs(sftp, remote_dir)
            for name in filenames:
                target = posixpath.join(remote_dir, name)
                try:
                    sftp.put(os.path.join(dirpath, name), target)
                except IOError as e:
                    raise _SftpOpError(target, e) from e

    @staticmethod
    def _sftp_should_fallback(error: Exception) -> bool:
        """SFTP 失败后是否属于通道/子系统故障而应回退 scp。

        - 传输层 errno / SSHException / EOFError / 子系统未启用 → 回退
        - 远端文件操作失败（_SftpOpError，put/mkdir 返回 SFTP 错误码）→ 不回退，
          否则会被 scp 回退（跳板机模式依赖 sshpass）掩盖成安装提示
        """
        cause = getattr(error, "cause", None) or error
        text = str(cause).lower()
        if isinstance(error, _SftpOpError):
            # 错误文本明确指向 SFTP 子系统不可用时仍按可回退处理
            return any(hint in text for hint in _SFTP_SUBSYSTEM_HINTS)
        if getattr(cause, "errno", None) in _SFTP_TRANSPORT_ERRNOS:
            return True
        if isinstance(cause, (paramiko.SSHException, EOFError, OSError)):
            return True
        return any(hint in text for hint in _SFTP_SUBSYSTEM_HINTS)

    @staticmethod
    def _is_sftp_permission_error(error: Exception) -> bool:
        """判断 SFTP 远端操作失败是否由写权限不足引起。"""
        cause = getattr(error, "cause", None) or error
        if getattr(cause, "errno", None) in (errno.EACCES, errno.EPERM):
            return True
        text = str(cause).lower()
        return "permission denied" in text or "access denied" in text

    def _sftp_failure_message(self, error: Exception, action: str) -> str:
        """把 SFTP 异常整理成可读的失败原因。"""
        remote_path = getattr(error, "remote_path", "") or ""
        cause = getattr(error, "cause", None) or error
        detail = str(cause).strip() or cause.__class__.__name__
        where = f"板端路径 {remote_path} " if remote_path else "板端"
        verb = "读取" if action == "文件下载" else "写入"
        if getattr(cause, "errno", None) == errno.ENOENT:
            return f"{action}失败: {where}不存在（SFTP: {detail}）"
        if self._is_sftp_permission_error(error):
            return (
                f"{action}失败: {where}无法{verb}（SFTP: {detail}）；"
                "当前 SSH 用户对该路径无权限，可勾选「sudo 中转」或更换目标路径"
            )
        return (
            f"{action}失败: {where}{verb}失败（SFTP: {detail}）；"
            "目标路径可能无写权限、磁盘已满或只读，可勾选「sudo 中转」后重试"
        )

    def upload_file(self, local_path: str, remote_path: str,
                    recursive: bool = False, timeout: int = 60) -> None:
        """上传本地文件/目录到板端。

        优先复用当前已建立的 SSH 连接走 SFTP——直连与跳板机模式都适用，
        且不依赖 sshpass。只有"SFTP 子系统不可用 / 连接不可用"时才回退
        scp；若 SFTP 已建立但目标路径无写权限，直接报权限失败，不再回退
        （跳板机模式下 scp 回退依赖 sshpass，会把真实原因掩盖成安装提示）。

        失败时抛出 RuntimeError，消息中带板端返回的错误信息。
        """
        if not os.path.exists(local_path):
            raise RuntimeError(f"本地路径不存在: {local_path}")

        sftp_error = ""
        if self.client is not None and not self.use_system_ssh:
            try:
                sftp = self.client.open_sftp()
            except Exception as e:
                # 板端未启用 sftp-server 等：打开 SFTP 失败，继续尝试 scp
                sftp_error = str(e)
            else:
                try:
                    channel = sftp.get_channel()
                    if channel is not None:
                        channel.settimeout(timeout)
                    self._sftp_upload(sftp, local_path, remote_path, recursive)
                except RuntimeError:
                    # 本地参数问题（如目录未启用递归）：原样抛出
                    raise
                except Exception as e:
                    if self._sftp_should_fallback(e):
                        sftp_error = str(getattr(e, "cause", None) or e)
                    else:
                        raise RuntimeError(
                            self._sftp_failure_message(e, "文件上传")) from e
                else:
                    return
                finally:
                    try:
                        sftp.close()
                    except Exception:
                        pass

        try:
            cmd, env, cleanup = self.build_scp_command(
                local_path,
                f"{self.config.username}@{self.config.host}:{remote_path}",
                recursive=recursive,
            )
        except Exception as e:
            msg = str(e)
            if sftp_error:
                msg = f"SFTP 上传失败: {sftp_error}；回退 scp 失败: {msg}"
            raise RuntimeError(msg)

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                env=env, start_new_session=True,
            )
        finally:
            try:
                cleanup()
            except Exception:
                pass

        if result.returncode != 0:
            err = (result.stderr or result.stdout
                   or f"exit={result.returncode}").strip()
            if sftp_error:
                err = f"{err}（SFTP: {sftp_error}）"
            raise RuntimeError(f"文件上传失败: {err}")

    def download_file(self, remote_path: str, local_path: str,
                      timeout: int = 60) -> None:
        """下载板端文件到本地。

        优先复用当前已建立的 SSH 连接走 SFTP——直连与跳板机模式都适用，
        且不依赖 sshpass；只有 SFTP 子系统不可用 / 连接不可用时才回退
        scp；SFTP 已建立但远端文件操作失败时直接上报真实原因，不再回退。

        失败时抛出 RuntimeError，消息中带板端返回的错误信息。
        """
        sftp_error = ""
        if self.client is not None and not self.use_system_ssh:
            try:
                sftp = self.client.open_sftp()
            except Exception as e:
                # 板端未启用 sftp-server 等：打开 SFTP 失败，继续尝试 scp
                sftp_error = str(e)
            else:
                try:
                    channel = sftp.get_channel()
                    if channel is not None:
                        channel.settimeout(timeout)
                    try:
                        sftp.get(remote_path, local_path)
                    except IOError as e:
                        raise _SftpOpError(remote_path, e) from e
                except Exception as e:
                    if self._sftp_should_fallback(e):
                        sftp_error = str(getattr(e, "cause", None) or e)
                    else:
                        raise RuntimeError(
                            self._sftp_failure_message(e, "文件下载")) from e
                else:
                    return
                finally:
                    try:
                        sftp.close()
                    except Exception:
                        pass

        try:
            cmd, env, cleanup = self.build_scp_command(
                f"{self.config.username}@{self.config.host}:{remote_path}",
                local_path,
            )
        except Exception as e:
            msg = str(e)
            if sftp_error:
                msg = f"SFTP 下载失败: {sftp_error}；回退 scp 失败: {msg}"
            raise RuntimeError(msg)

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                env=env, start_new_session=True,
            )
        finally:
            try:
                cleanup()
            except Exception:
                pass

        if result.returncode != 0:
            err = (result.stderr or result.stdout
                   or f"exit={result.returncode}").strip()
            if sftp_error:
                err = f"{err}（SFTP: {sftp_error}）"
            raise RuntimeError(f"文件下载失败: {err}")

    def _run_system_ssh(self, remote_command: str, timeout: int | None = None, force_tty: bool = False) -> subprocess.CompletedProcess:
        """通过 system OpenSSH 执行远程命令。

        直连模式：SSH_ASKPASS 传递密码
        跳板机模式：sshpass 包裹（ProxyCommand 内的 sshpass 处理跳板机密码）
        """
        use_sshpass = self.config.login_mode == "jump"

        askpass_dir = None
        askpass_path = None
        if not use_sshpass:
            # 直连模式：仍用 SSH_ASKPASS（向后兼容）
            askpass_dir = tempfile.mkdtemp(prefix="ssh_askpass_")
            askpass_path = os.path.join(askpass_dir, "askpass.sh")

        try:
            env = os.environ.copy()
            env.setdefault("LC_ALL", "C.UTF-8")

            ssh_cmd = self._build_ssh_base_command(force_tty=force_tty) + [remote_command]

            if use_sshpass:
                # 跳板机模式：sshpass -p target_pwd 包裹整个 ssh 命令
                cmd = ["sshpass", "-p", self.config.password] + ssh_cmd
            else:
                # 直连模式：SSH_ASKPASS
                with open(askpass_path, "w", encoding="utf-8") as f:
                    f.write("#!/bin/sh\n")
                    f.write(f"echo {shlex.quote(self.config.password)}\n")
                os.chmod(askpass_path, 0o700)
                cmd = ssh_cmd
                env["DISPLAY"] = env.get("DISPLAY", ":999")
                env["SSH_ASKPASS"] = askpass_path
                env["SSH_ASKPASS_REQUIRE"] = "force"

            effective_timeout = timeout or self.config.timeout
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                start_new_session=True,
            )
            self._current_process = proc
            try:
                stdout, stderr = proc.communicate(timeout=effective_timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                stdout, stderr = proc.communicate(timeout=5)
            finally:
                self._current_process = None

            return subprocess.CompletedProcess(
                args=cmd, returncode=proc.returncode,
                stdout=stdout or "", stderr=stderr or "",
            )
        finally:
            if askpass_path:
                try:
                    os.remove(askpass_path)
                except Exception:
                    pass
            if askpass_dir:
                try:
                    os.rmdir(askpass_dir)
                except Exception:
                    pass

    def _should_fallback_to_system_ssh(self, error: Exception) -> bool:
        message = str(error).lower()
        is_cipher_issue = isinstance(error, paramiko.ssh_exception.IncompatiblePeer) or "no acceptable ciphers" in message
        if not is_cipher_issue:
            return False
        # 跳板机模式需要 sshpass 来传递双密码
        if self.config.login_mode == "jump" and not self._has_sshpass():
            return False
        return True

    def _connect_with_system_ssh(self) -> bool:
        result = self._run_system_ssh("true", timeout=self.config.timeout)
        if result.returncode == 0:
            self.use_system_ssh = True
            self.last_error = ""
            return True

        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        self.last_error = stderr or stdout or f"OpenSSH 返回码 {result.returncode}"
        return False

    def connect(self) -> bool:
        self.use_system_ssh = False
        self.last_error = ""
        try:
            if self.config.login_mode == "jump":
                self.jump_client = paramiko.SSHClient()
                self.jump_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                self.jump_client.connect(
                    hostname=self.config.jump_host,
                    port=self.config.jump_port,
                    username=self.config.jump_username,
                    password=self.config.jump_password,
                    timeout=self.config.timeout,
                )

                jump_transport = self.jump_client.get_transport()
                jump_channel = jump_transport.open_channel(
                    "direct-tcpip",
                    (self.config.host, self.config.port),
                    ("127.0.0.1", 0),
                )

                self.client = paramiko.SSHClient()
                self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                self.client.connect(
                    hostname=self.config.host,
                    port=self.config.port,
                    username=self.config.username,
                    password=self.config.password,
                    timeout=self.config.timeout,
                    sock=jump_channel,
                )
            else:
                self.client = paramiko.SSHClient()
                self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                self.client.connect(
                    hostname=self.config.host,
                    port=self.config.port,
                    username=self.config.username,
                    password=self.config.password,
                    timeout=self.config.timeout,
                )
            return True
        except Exception as e:
            self.last_error = str(e)
            print(f"SSH 连接失败: {e}")
            self.disconnect()
            if self._should_fallback_to_system_ssh(e):
                try:
                    return self._connect_with_system_ssh()
                except Exception as fallback_error:
                    self.last_error = str(fallback_error)
                    print(f"OpenSSH 回退失败: {fallback_error}")
            else:
                # cipher 不兼容但无法回退（跳板机模式缺 sshpass）
                msg = str(e).lower()
                if "no acceptable ciphers" in msg or isinstance(e, paramiko.ssh_exception.IncompatiblePeer):
                    if self.config.login_mode == "jump" and not self._has_sshpass():
                        self.last_error = (
                            "目标设备仅提供当前 Paramiko 不支持的加密套件，"
                            "跳板机模式需要 sshpass 工具来自动回退 OpenSSH。"
                            "请安装：sudo apt install sshpass。"
                            f"原始错误：{e}"
                        )
            return False

    def test_connection(self) -> tuple[bool, str]:
        if self.connect():
            mode_text = "跳板机" if self.config.login_mode == "jump" else "直连"
            suffix = "（已自动切换为 OpenSSH 兼容模式）" if self.use_system_ssh else ""
            self.disconnect()
            return True, f"SSH {mode_text}连接测试成功{suffix}"

        detail = self.last_error or "请检查主机、账号、密码或跳板机配置"
        if "no acceptable ciphers" in detail.lower():
            detail = f"目标设备仅提供当前 Paramiko 不支持的加密套件：{detail}"
        return False, f"SSH 连接测试失败：{detail}"

    def execute(self, cmd: str, timeout: int = 30, force_tty: bool = False) -> tuple:
        """执行命令，返回 (exit_code, stdout, stderr)

        对于后台命令（nohup ... &），确保不会因为 channel 未关闭而永久阻塞。
        """
        if self.use_system_ssh:
            result = self._run_system_ssh(cmd, timeout=timeout, force_tty=force_tty)
            return result.returncode, result.stdout, result.stderr

        if not self.client:
            raise RuntimeError("SSH 未连接")

        transport = self.client.get_transport()
        channel = transport.open_session()
        channel.settimeout(timeout)

        if force_tty:
            channel.get_pty()

        channel.exec_command(cmd)

        # 读取 stdout/stderr 带超时保护
        import time
        stdout_data = b""
        stderr_data = b""
        start = time.time()

        while True:
            elapsed = time.time() - start
            if elapsed >= timeout:
                break
            # 检查 channel 是否已经关闭（命令结束）
            if channel.exit_status_ready():
                # 命令已结束，读取剩余数据
                while channel.recv_ready():
                    stdout_data += channel.recv(65536)
                while channel.recv_stderr_ready():
                    stderr_data += channel.recv_stderr(65536)
                break
            # 读取可用数据
            if channel.recv_ready():
                stdout_data += channel.recv(65536)
            if channel.recv_stderr_ready():
                stderr_data += channel.recv_stderr(65536)
            # 短暂等待避免 busy loop
            time.sleep(0.05)

        exit_code = channel.recv_exit_status() if channel.exit_status_ready() else 0
        channel.close()

        return (
            exit_code,
            stdout_data.decode("utf-8", errors="replace"),
            stderr_data.decode("utf-8", errors="replace"),
        )

    def _open_system_ssh_pty(self, remote_command: str | None = None,
                              timeout: int = 300) -> SystemSSHChannel:
        """通过 system ssh -tt 打开交互式 PTY 通道。

        与 Paramiko channel 接口兼容，executor_adapter 无需区分底层实现。

        直连模式：SSH_ASKPASS 传递密码
        跳板机模式：sshpass 包裹（ProxyCommand 内的 sshpass 处理跳板机密码）
        """
        use_sshpass = self.config.login_mode == "jump"

        askpass_dir = None
        askpass_path = None
        cleanup_fn = None

        env = os.environ.copy()
        env.setdefault("LC_ALL", "C.UTF-8")

        ssh_cmd = self._build_ssh_base_command(force_tty=True)
        if remote_command:
            ssh_cmd.append(remote_command)

        if use_sshpass:
            # 跳板机模式：sshpass -p target_pwd 包裹
            cmd = ["sshpass", "-p", self.config.password] + ssh_cmd
        else:
            # 直连模式：SSH_ASKPASS
            askpass_dir = tempfile.mkdtemp(prefix="ssh_askpass_")
            askpass_path = os.path.join(askpass_dir, "askpass.sh")
            with open(askpass_path, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n")
                f.write(f"echo {shlex.quote(self.config.password)}\n")
            os.chmod(askpass_path, 0o700)
            cmd = ssh_cmd
            env["DISPLAY"] = env.get("DISPLAY", ":999")
            env["SSH_ASKPASS"] = askpass_path
            env["SSH_ASKPASS_REQUIRE"] = "force"

            _dir, _path = askpass_dir, askpass_path
            def cleanup_fn():
                try:
                    os.remove(_path)
                except Exception:
                    pass
                try:
                    os.rmdir(_dir)
                except Exception:
                    pass

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # 合并 stderr 到 stdout
            bufsize=0,                 # unbuffered，select 可即时感知
            env=env,
            start_new_session=True,
        )

        channel = SystemSSHChannel(proc, cleanup_fn)
        self._pty_channels.append(channel)
        return channel

    def open_interactive_channel(self, cmd: str, timeout: int = 300):
        """打开 PTY 交互通道（执行指定命令）。

        Paramiko 模式：exec_command + get_pty
        System SSH 模式：ssh -tt <cmd>（SystemSSHChannel 包装）
        """
        if self.use_system_ssh:
            return self._open_system_ssh_pty(remote_command=cmd, timeout=timeout)

        if not self.client:
            raise RuntimeError("SSH 未连接")
        channel = self.client.get_transport().open_session()
        channel.get_pty()
        channel.exec_command(cmd)
        return channel

    def open_shell_channel(self, timeout: int = 300):
        """打开持久化交互 shell（invoke_shell）。

        Paramiko 模式：invoke_shell()
        System SSH 模式：ssh -tt（无命令 → 进入登录 shell）
        """
        if self.use_system_ssh:
            return self._open_system_ssh_pty(remote_command=None, timeout=timeout)

        if not self.client:
            raise RuntimeError("SSH 未连接")
        channel = self.client.get_transport().open_session()
        channel.settimeout(timeout)
        channel.get_pty(width=200, height=50)
        channel.invoke_shell()
        return channel

    def disconnect(self):
        self.use_system_ssh = False
        self.abort()
        if self.client:
            self.client.close()
            self.client = None
        if self.jump_client:
            self.jump_client.close()
            self.jump_client = None

    def abort(self):
        """强制终止当前正在执行的 SSH 子进程和 PTY 通道。"""
        # 终止普通 execute 的子进程
        proc = self._current_process
        if proc and proc.poll() is None:
            try:
                import signal
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, OSError):
                try:
                    proc.kill()
                except Exception:
                    pass
        # 关闭所有 SystemSSHChannel PTY 通道
        for ch in list(self._pty_channels):
            try:
                ch.close()
            except Exception:
                pass
        self._pty_channels.clear()