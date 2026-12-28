"""从板端下载的用例图片在后端服务器的目录约定。

图片不再由前端配置本地路径，统一保存在后端。绑定项目时保存在项目目录
``runtime/creator_projects/<project_id>/case_images`` 下（随项目删除）；
未绑定项目 / 旧数据使用默认 ``backend/runtime/case_images``（可用环境变量
``CASE_IMAGE_STORAGE_ROOT`` 覆盖）。目录按「前端 IP + 测试用例文件名」
隔离，同一台后端服务可以被多个前端共用而互不串台::

    <图片根目录>/<前端 IP>/<测试用例名称（上传文件名去扩展名）>/<sheet_dir>/<case_id>/*.png

同一 ``case_id`` 会在「功能测试」「故障测试」等不同 Sheet 里重复出现，
按 ``case_id`` 平铺存放会让两个表共享同一批图片（下载结果 Excel 时
图片会同时出现在两个 Sheet 的同一行上）。新布局因此带上 Sheet 维度：

新布局::

    <用例图片基目录>/<sheet_dir>/<case_id>/*.png

旧布局（历史数据，仅在没有对应 Sheet 目录时作为兜底）::

    <用例图片基目录>/<case_id>/*.png
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_INVALID_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')
_INVALID_SEGMENT_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t\x00-\x1f]+')
_MAX_SHEET_DIR_LEN = 60
_MAX_SEGMENT_LEN = 80

# backend/ 目录：默认图片根目录基于它定位，避免依赖启动时的工作目录
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_STORAGE_ROOT = _BACKEND_DIR / "runtime" / "case_images"


def image_storage_root(project_id: str = "") -> str:
    """后端图片根目录（绝对路径）。

    - 传入合法项目 ID 时：``<项目目录>/case_images``（项目内数据，随项目删除）；
    - 否则：默认 ``<backend>/runtime/case_images``，设置环境变量
      ``CASE_IMAGE_STORAGE_ROOT`` 时优先使用该路径（测试/部署迁移用）。
    """
    pid = str(project_id or "").strip()
    if pid:
        try:
            from app.core import creator_store

            if creator_store.project_exists(pid):
                return os.path.abspath(creator_store.case_images_dir(pid))
        except Exception:
            pass
    raw = (os.environ.get("CASE_IMAGE_STORAGE_ROOT") or "").strip()
    if raw:
        return os.path.abspath(os.path.expanduser(raw))
    return str(_DEFAULT_STORAGE_ROOT)


def _sanitize_segment(value: str, fallback: str) -> str:
    """把任意字符串转成可安全用作单级目录名的片段。"""
    text = _INVALID_SEGMENT_CHARS.sub("_", str(value or "").strip())
    text = text.strip(" .")
    if not text or text in (".", ".."):
        return fallback
    return text[:_MAX_SEGMENT_LEN]


def client_ip_dir_name(client_ip: str) -> str:
    """前端 IP 转成目录名：去掉 IPv4 映射前缀并清理非法字符。"""
    raw = str(client_ip or "").strip()
    if raw.lower().startswith("::ffff:"):
        raw = raw[7:]
    return _sanitize_segment(raw, fallback="unknown")


def test_case_dir_name(test_case_name: str) -> str:
    """测试用例名称（上传文件名，可带扩展名/路径）转成目录名。"""
    raw = str(test_case_name or "").strip().replace("\\", "/")
    base = os.path.basename(raw)
    stem = os.path.splitext(base)[0] or base
    return _sanitize_segment(stem, fallback="未命名用例")


def image_base_dir(client_ip: str, test_case_name: str, project_id: str = "") -> str:
    """某「前端 IP + 测试用例」的图片基目录（Sheet/case_id 在其下）。

    project_id 非空且项目存在时落在项目目录的 ``case_images/`` 下；
    否则使用全局 ``runtime/case_images``（旧数据 / 未绑定项目）。
    """
    return os.path.join(
        image_storage_root(project_id),
        client_ip_dir_name(client_ip),
        test_case_dir_name(test_case_name),
    )


def resolve_client_ip(request) -> str:
    """从请求中取前端 IP（优先反向代理写入的 X-Forwarded-For / X-Real-IP）。"""
    if request is None:
        return ""
    headers = getattr(request, "headers", None) or {}
    for key in ("x-forwarded-for", "x-real-ip"):
        value = headers.get(key)
        if value:
            text = str(value).split(",")[0].strip()
            if text:
                return text
    client = getattr(request, "client", None)
    host = getattr(client, "host", "") if client else ""
    return str(host or "").strip()


def sheet_dir_name(source_sheet: str) -> str:
    """把 Sheet 名转成可安全用作目录名的片段（空串表示不使用 Sheet 维度）。"""
    name = _INVALID_CHARS.sub("_", (source_sheet or "").strip())
    return name.strip(" .")[:_MAX_SHEET_DIR_LEN]


def case_image_dir(base: str, case_id: str, source_sheet: str = "") -> str:
    """该用例本轮应写入的目录（带 Sheet 维度；Sheet 为空时退回旧布局）。"""
    base_abs = os.path.abspath(os.path.expanduser(base))
    slug = sheet_dir_name(source_sheet)
    if not slug:
        return os.path.join(base_abs, case_id)
    return os.path.join(base_abs, slug, case_id)


def legacy_case_image_dir(base: str, case_id: str) -> str:
    """旧布局目录（不带 Sheet 维度）。"""
    return os.path.join(os.path.abspath(os.path.expanduser(base)), case_id)


def resolve_case_image_dir(
    base: str, case_id: str, source_sheet: str = ""
) -> tuple[str, str]:
    """解析读取用的图片目录。

    返回 ``(目录, 布局)``，布局为 ``"sheet"`` / ``"legacy"`` / ``"none"``：
    - 带 Sheet 维度且目录存在 → 新布局，直接使用；
    - 否则旧布局目录存在 → 兜底使用（历史数据）；
    - 都不存在 → ``(旧布局路径, "none")``，供调用方判断是否真的没有图片。
    """
    slug = sheet_dir_name(source_sheet)
    if slug:
        new_dir = case_image_dir(base, case_id, source_sheet)
        if os.path.isdir(new_dir):
            return new_dir, "sheet"
    legacy = legacy_case_image_dir(base, case_id)
    if os.path.isdir(legacy):
        return legacy, "legacy"
    if slug:
        return case_image_dir(base, case_id, source_sheet), "none"
    return legacy, "none"
