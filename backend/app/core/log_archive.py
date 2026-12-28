"""测试日志归档：把每次执行的完整日志另存到工作区配置的目录。

内部日志仍写在 ``logs/<session_id>/``（接口按该目录做安全校验，并记录在
用例的 ``log_file`` 上）。本模块负责把同一份内容再归档一份到用户指定的
目录，结构为::

    <log_archive_path>/<Sheet>/<用例编号>/<时间戳>/
        <时间戳>.log                 完整执行日志（不受「执行日志上限」截断）
        <时间戳>.term.log            板端终端原始输出（按终端分段）
        <时间戳>.terminals.json      终端清单（终端标签 → 日志文件）

用例文件夹内部再按执行时间建子文件夹（``YYYYMMDD_HHMMSS``），每次执行
单独一个文件夹，重复执行不会互相覆盖；同秒重名时追加序号兜底。

每次执行任务的过程日志（「执行日志」页同源内容）由 execution_log 模块写入::

    <log_archive_path>/执行日志/<时间戳>_<run_id>.log
    <log_archive_path>/执行日志/<时间戳>_<run_id>.json
"""
from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from typing import List, Optional, Tuple

from app.core.terminal_log import MANIFEST_SUFFIX, TERMINAL_LOG_SUFFIX

# 目录/文件名中的非法字符（Windows 与 POSIX 取并集，日志可能被拷走）
_INVALID_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]+')
# Sheet / 用例编号作为目录名时的长度上限，避免超长路径
_MAX_DIR_LEN = 60


def safe_dir_name(value: str, fallback: str = "") -> str:
    """把 Sheet 名 / 用例编号转成可安全用作目录名的片段。"""
    name = _INVALID_CHARS.sub("_", str(value or "").strip())
    name = name.strip(" .")
    # 「.」「..」不能作为目录名
    if name in ("", ".", ".."):
        return fallback
    return name[:_MAX_DIR_LEN]


def archive_base_dir(workspace) -> str:
    """归档根目录（绝对路径）；未启用或未配置时返回空字符串。"""
    if not getattr(workspace, "log_archive_enabled", False):
        return ""
    raw = str(getattr(workspace, "log_archive_path", "") or "").strip()
    if not raw:
        return ""
    return os.path.abspath(os.path.expanduser(raw))


def case_archive_dir(workspace, source_sheet: str, case_id: str) -> str:
    """某条用例的归档目录：``<归档根>/<Sheet>/<用例编号>``。

    没有配置归档时返回空字符串。Sheet 为空时不加这一层，直接放在根目录下
    的用例编号目录里，避免生成 ``/`` 或空名目录。
    """
    base = archive_base_dir(workspace)
    if not base:
        return ""
    sheet = safe_dir_name(source_sheet)
    case = safe_dir_name(case_id, fallback="未命名用例")
    return os.path.join(base, sheet, case) if sheet else os.path.join(base, case)


def _unique_run_dir(directory: str, stamp: str) -> str:
    """在用例目录内生成不重名的执行时间文件夹名（``<时间戳>``，冲突时追加序号）。"""
    name = stamp
    for index in range(1, 1000):
        if not os.path.exists(os.path.join(directory, name)):
            return name
        name = f"{stamp}_{index}"
    return f"{stamp}_{os.getpid()}"


def archive_case_logs(workspace, case, *, log_content: str,
                      log_file: str = "",
                      terminal_paths: Optional[dict] = None,
                      terminal_labels: Optional[List[str]] = None,
                      reuse_stem: str = "") -> Tuple[str, str, str]:
    """把一条用例的完整日志归档到配置目录，返回 ``(状态, 说明, 文件基名)``。

    - ``log_content``：完整执行日志（调用方传入未经上限截断的内容）；
    - ``log_file``：内部日志文件路径，用于复制同名的终端级日志文件；
    - ``terminal_paths`` / ``terminal_labels``：执行期间按终端落盘的文件，
      归档时一并复制，目录结构与内部一致；
    - ``reuse_stem``：复用已归档的执行时间文件夹名（同一用例追加写入时覆盖
      同一份归档，而不是每写一次多一个文件夹）。

    归档失败只返回错误说明，不影响测试执行与判定。
    """
    case_dir = case_archive_dir(
        workspace,
        getattr(case, "source_sheet", "") or "",
        getattr(case, "case_id", "") or "",
    )
    if not case_dir:
        return "disabled", "未启用日志归档或未配置归档路径", ""

    target_dir = case_dir
    try:
        os.makedirs(case_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = reuse_stem or _unique_run_dir(case_dir, stamp)
        # 单条用例文件夹内部按执行时间建子文件夹，同一轮执行的日志都在里面
        target_dir = os.path.join(case_dir, stem)
        os.makedirs(target_dir, exist_ok=True)

        if log_content is not None:
            with open(os.path.join(target_dir, f"{stem}.log"), "w",
                      encoding="utf-8") as f:
                f.write(log_content or "")

        copied = 0
        for label in (terminal_labels or []):
            src = (terminal_paths or {}).get(label)
            if not src or not os.path.isfile(src):
                continue
            safe_label = safe_dir_name(label, fallback="terminal")
            dest = os.path.join(
                target_dir, f"{stem}.{safe_label}{TERMINAL_LOG_SUFFIX}")
            try:
                shutil.copyfile(src, dest)
                copied += 1
            except OSError:
                continue

        if not copied and log_file:
            # 没有显式传入终端文件时，按内部日志基名找同名终端日志复制
            copied = _copy_sibling_terminal_logs(log_file, target_dir, stem)

        detail = f"已归档到 {target_dir}"
        if copied:
            detail += f"（含 {copied} 个终端日志）"
        return "ok", detail, stem
    except Exception as exc:  # 归档失败不影响测试
        return "error", f"归档到 {target_dir} 失败: {exc}", ""


def check_archive_path(path: str) -> Tuple[bool, str, str]:
    """检查归档目录是否可用，返回 ``(是否可用, 说明, 解析后的绝对路径)``。

    目录不存在时尝试创建（``<路径>/.write_test`` 写一个空文件验证可写）；
    解析后的绝对路径同时返回，供前端展示 ``~`` 展开后的真实位置。
    """
    raw = str(path or "").strip()
    if not raw:
        return False, "请先填写日志归档路径", ""
    resolved = os.path.abspath(os.path.expanduser(raw))
    try:
        os.makedirs(resolved, exist_ok=True)
        probe = os.path.join(resolved, ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("")
        os.remove(probe)
    except Exception as exc:
        return False, f"目录不可写: {exc}", resolved
    return True, f"目录可用: {resolved}", resolved


def _copy_sibling_terminal_logs(log_file: str, target_dir: str,
                                stem: str) -> int:
    """复制内部日志旁边的终端级日志（``<基名>.<终端>.term.log`` 等）。"""
    base = os.path.splitext(os.path.abspath(log_file))[0]
    base_name = os.path.basename(base)
    directory = os.path.dirname(base)
    if not os.path.isdir(directory):
        return 0
    copied = 0
    for name in sorted(os.listdir(directory)):
        if name == f"{base_name}{MANIFEST_SUFFIX}":
            dest_name = f"{stem}{MANIFEST_SUFFIX}"
        elif name.startswith(base_name + ".") and name.endswith(TERMINAL_LOG_SUFFIX):
            label = name[len(base_name) + 1:-len(TERMINAL_LOG_SUFFIX)]
            dest_name = f"{stem}.{label}{TERMINAL_LOG_SUFFIX}"
        else:
            continue
        try:
            shutil.copyfile(os.path.join(directory, name),
                            os.path.join(target_dir, dest_name))
            copied += 1
        except OSError:
            continue
    return copied
