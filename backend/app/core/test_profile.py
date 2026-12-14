"""测试侧平台化：Profile 加载与 Oracle 映射（P4）。

Profile 分层：
    profiles/defaults.yaml        所有项目共享的默认判据映射与阈值
    profiles/projects/<name>.yaml 项目级差异，只写与 defaults 不同的部分
    profiles/boards/<name>.yaml   板卡能力（可选，由项目 profile 引用）

加载顺序：先读 defaults，再按项目 profile 覆盖（深合并）。
项目 profile 缺失 / 非法 → 静默回落到 defaults，不改变现有解析行为。
"""
from __future__ import annotations

import copy
import os
from typing import Any, Optional

import yaml


# 相对 backend 运行目录；测试中会被 monkeypatch 到临时目录
PROFILES_DIR = os.path.join("runtime", "profiles")

_DEFAULT_PROFILE: dict = {
    "name": "defaults",
    "criterion_mapping": {
        "log_keyword_present": {"oracle": "keyword", "threshold": 0.8},
        "log_keyword_absent": {"oracle": "absent"},
        "return_code_zero": {"oracle": "return_code"},
        "file_exists_yuv": {"oracle": "file"},
        "long_run_no_error": {"oracle": "duration"},
        "loop_no_error": {"oracle": "loop"},
    },
    "oracles": {},
    "semantic_hints": [],
}


def _read_yaml(path: str) -> Optional[dict]:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data if isinstance(data, dict) else None
    except (OSError, yaml.YAMLError):
        return None


def _deep_merge(base: dict, override: dict) -> dict:
    """递归合并：override 覆盖 base；嵌套 dict 逐键合并，其余类型直接替换。"""
    result = copy.deepcopy(base)
    for key, val in (override or {}).items():
        if isinstance(val, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = copy.deepcopy(val)
    return result


def _default_profile() -> dict:
    """内置默认 profile；若磁盘上有 defaults.yaml 则以它为准，逐键补齐内置项。"""
    disk = _read_yaml(os.path.join(PROFILES_DIR, "defaults.yaml"))
    if not disk:
        return copy.deepcopy(_DEFAULT_PROFILE)
    return _deep_merge(_DEFAULT_PROFILE, disk)


def load_board(board_profile: str = "") -> dict:
    """加载板卡 profile（相对 PROFILES_DIR）。为空/缺失/非法返回空 dict。

    只做语法与类型校验，切面校验交给 profile_schema.validate_file。
    路径越界（``..``、绝对路径）一律视为非法。
    """
    ref = (board_profile or "").strip()
    if not ref:
        return {}
    if os.path.isabs(ref) or os.pardir in ref.replace("\\", "/").split("/"):
        return {}
    if not ref.startswith("boards/"):
        ref = f"boards/{ref}"
    if not ref.endswith(".yaml"):
        ref += ".yaml"
    data = _read_yaml(os.path.join(PROFILES_DIR, *ref.split("/")))
    return data or {}


def load_profile(project_profile: str = "") -> dict:
    """加载最终生效的 profile。

    project_profile 可写相对路径（"projects/chery.yaml"）或绝对路径；
    为空、不存在或非法时返回 defaults。

    项目 profile 写了 ``board:`` 时按 defaults → 板卡 → 项目 的顺序合并，
    板卡层用来放置硬件能力（fps 上限、工作目录、跳板机等），
    项目层仍然最后生效。
    """
    base = _default_profile()
    if not project_profile:
        return base

    path = project_profile
    if not os.path.isabs(path):
        path = os.path.join(PROFILES_DIR, project_profile)
    override = _read_yaml(path)
    # 非映射内容的（含解析成功但结果不是 dict 的）一律视为非法，回落 defaults
    if not isinstance(override, dict) or not override:
        return base
    override = dict(override)

    # 项目文件未显式写 name 时，用文件名兜底（避免被 defaults 的 name 覆盖）
    stem = os.path.splitext(os.path.basename(path))[0]
    override.setdefault("name", stem)

    board_ref = override.get("board")
    if isinstance(board_ref, str) and board_ref.strip():
        # 项目文件里的 board 只是一条引用（"boards/imx728.yaml"），
        # 不能把它合并进结果覆盖板卡的 board 段
        override.pop("board", None)
        board = load_board(board_ref)
        if board:
            merged_board = _deep_merge(base, board)
            # 板卡文件自己的 name 用于追溯，不要覆盖项目名
            if "name" in board:
                merged_board["board_name"] = board["name"]
            return _deep_merge(merged_board, override)
    return _deep_merge(base, override)


def resolve_oracle(profile: dict, criterion_type: str) -> dict:
    """返回某个判据类型在该 profile 下应使用的 oracle 配置。

    未登记的判据返回空 dict，调用方据此走原有逻辑。
    """
    mapping = (profile or {}).get("criterion_mapping") or {}
    spec = mapping.get(criterion_type)
    return dict(spec) if isinstance(spec, dict) else {}


def keyword_threshold(profile: dict) -> float:
    """取 log_keyword_present 的匹配阈值，默认 0.8。"""
    spec = resolve_oracle(profile, "log_keyword_present")
    try:
        return float(spec.get("threshold", 0.8))
    except (TypeError, ValueError):
        return 0.8
