"""用例日志在后端服务器的目录约定。

日志不再由前端配置保存路径，与图片下载目录保持同一套逻辑：统一保存在后端。
绑定项目时保存在项目目录 ``runtime/creator_projects/<project_id>/case_logs`` 下
（随项目删除）；未绑定项目 / 旧数据使用默认 ``backend/runtime/case_logs``
（可用环境变量 ``CASE_LOG_STORAGE_ROOT`` 覆盖），目录按「前端 IP + 测试用例
文件名（上传文件名去扩展名）」隔离，同一台后端服务可以被多个前端共用而互不串台::

    <日志根目录>/<前端 IP>/<测试用例名称>/<Sheet>/<用例编号>/<执行时间 YYYYMMDD_HHMMSS>/
        <时间戳>.log                 完整执行日志（不受「执行日志上限」截断）
        <时间戳>.<终端>.term.log      板端终端原始输出（按终端分段）
        <时间戳>.terminals.json       终端清单（终端标签 → 日志文件）

本次执行的过程日志（「执行日志」页同源内容）放在同一日志基目录下::

    <日志根目录>/<前端 IP>/<测试用例名称>/执行日志/<时间戳>_<run_id>.log
    <日志根目录>/<前端 IP>/<测试用例名称>/执行日志/<时间戳>_<run_id>.json

同一 ``case_id`` 会在「功能测试」「故障测试」等不同 Sheet 里重复出现，日志
目录与图片一致带上 Sheet 维度:

    <日志基目录>/<Sheet>/<用例编号>/<执行时间>/
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from app.core.image_store import (
    client_ip_dir_name,
    resolve_client_ip,
    test_case_dir_name,
)

# backend/ 目录：默认日志根目录基于它定位，避免依赖启动时的工作目录
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_STORAGE_ROOT = _BACKEND_DIR / "runtime" / "case_logs"

# 日志基目录下存放执行过程日志的子目录（与 <Sheet>/<用例编号>/<执行时间>/ 并列）
EXECUTION_LOG_SUBDIR = "执行日志"

# 目录/文件名中的非法字符（Windows 与 POSIX 取并集，日志可能被拷走）
_INVALID_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]+')
# Sheet / 用例编号作为目录名时的长度上限，避免超长路径
_MAX_DIR_LEN = 60


def log_storage_root(project_id: str = "") -> str:
    """后端日志根目录（绝对路径）。

    - 传入合法项目 ID 时：``<项目目录>/case_logs``（项目内数据，随项目删除）；
    - 否则：默认 ``<backend>/runtime/case_logs``，设置环境变量
      ``CASE_LOG_STORAGE_ROOT`` 时优先使用该路径（测试/部署迁移用）。
    """
    pid = str(project_id or "").strip()
    if pid:
        try:
            from app.core import creator_store

            if creator_store.project_exists(pid):
                return os.path.abspath(creator_store.case_logs_dir(pid))
        except Exception:
            pass
    raw = (os.environ.get("CASE_LOG_STORAGE_ROOT") or "").strip()
    if raw:
        return os.path.abspath(os.path.expanduser(raw))
    return str(_DEFAULT_STORAGE_ROOT)


def safe_dir_name(value: str, fallback: str = "") -> str:
    """把 Sheet 名 / 用例编号转成可安全用作目录名的片段。"""
    name = _INVALID_CHARS.sub("_", str(value or "").strip())
    name = name.strip(" .")
    # 「.」「..」不能作为目录名
    if name in ("", ".", ".."):
        return fallback
    return name[:_MAX_DIR_LEN]


def log_base_dir(client_ip: str, test_case_name: str, project_id: str = "") -> str:
    """某「前端 IP + 测试用例」的日志基目录（Sheet/用例编号在其下）。

    project_id 非空且项目存在时落在项目目录的 ``case_logs/`` 下；
    否则使用全局 ``runtime/case_logs``（旧数据 / 未绑定项目）。
    """
    return os.path.join(
        log_storage_root(project_id),
        client_ip_dir_name(client_ip),
        test_case_dir_name(test_case_name),
    )


def execution_log_dir(log_base: str) -> str:
    """某日志基目录下存放执行过程日志的目录。"""
    base = str(log_base or "").strip()
    if not base:
        return ""
    return os.path.join(
        os.path.abspath(os.path.expanduser(base)),
        EXECUTION_LOG_SUBDIR,
    )


def log_case_dir(base: str, source_sheet: str, case_id: str) -> str:
    """某条用例在日志基目录下的文件夹：``<基目录>/<Sheet>/<用例编号>``。

    Sheet 为空时不加这一层，直接放在基目录下的用例编号目录里，避免生成
    ``/`` 或空名目录。
    """
    base_abs = os.path.abspath(os.path.expanduser(base))
    sheet = safe_dir_name(source_sheet)
    case = safe_dir_name(case_id, fallback="未命名用例")
    return os.path.join(base_abs, sheet, case) if sheet else os.path.join(base_abs, case)


def resolve_case_log_dir(
    base: str, case_id: str, source_sheet: str = ""
) -> tuple[str, str]:
    """解析读取 / 下载用的日志目录。

    返回 ``(目录, 布局)``，布局为 ``"sheet"`` / ``"legacy"`` / ``"none"``：
    - 带 Sheet 维度且目录存在 → 新布局；
    - 否则不带 Sheet 的旧布局目录存在 → 兜底（历史数据）；
    - 都不存在 → ``(新布局路径, "none")``。
    """
    base_abs = str(base or "").strip()
    if not base_abs:
        return "", "none"
    sheet = safe_dir_name(source_sheet)
    if sheet:
        new_dir = log_case_dir(base_abs, source_sheet, case_id)
        if os.path.isdir(new_dir):
            return new_dir, "sheet"
    legacy = os.path.join(os.path.abspath(os.path.expanduser(base_abs)),
                          safe_dir_name(case_id, fallback="未命名用例"))
    if os.path.isdir(legacy):
        return legacy, "legacy"
    if sheet:
        return log_case_dir(base_abs, source_sheet, case_id), "none"
    return legacy, "none"


def allowed_log_roots() -> list[str]:
    """接口读取日志时允许访问的根目录。

    包含全局日志根目录、历史 ``logs/``，以及各项目目录下的
    ``case_logs/`` 与 ``logs/``（项目内的归档日志 / 会话日志）。
    """
    roots = [os.path.abspath(log_storage_root()), os.path.abspath("logs")]
    try:
        from app.core import creator_store

        base = creator_store.BASE_DIR
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            try:
                if not os.path.isfile(creator_store._project_file(name)):
                    continue
            except Exception:
                continue
            for sub in ("case_logs", "logs"):
                candidate = os.path.join(base, name, sub)
                if os.path.isdir(candidate):
                    roots.append(os.path.abspath(candidate))
    except Exception:
        pass
    unique: list[str] = []
    for root in roots:
        if root not in unique:
            unique.append(root)
    return unique
