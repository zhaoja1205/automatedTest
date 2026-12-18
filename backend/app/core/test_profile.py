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


def normalize_inline_board(board: dict) -> dict:
    """把界面表单填的板卡配置归一化成板卡层的形状。

    两种写法都接受：
    - 形如 ``{"board": {...}, "middle": {...}, "components": [...]}`` 的整层写法
    - 形如 ``{"host": ..., "password": ..., "workdir": ...}`` 的扁平字段写法，
      会被包成 ``{"board": {...}}``

    扁平写法是给界面表单用的（用户只看到 IP / 密码 / 工作目录几个输入框），
    归一化之后与 ``boards/*.yaml`` 的板卡层语义一致，凭据解析无需分叉。
    """
    if not isinstance(board, dict) or not board:
        return {}
    layer_keys = {"board", "middle", "components", "paths"}
    if layer_keys & set(board):
        return dict(board)
    return {"board": dict(board)}


def load_board(board_profile: Any = "") -> dict:
    """加载板卡 profile。

    ``board_profile`` 可以是：
    - 空串 / None：返回空 dict（不做硬件匹配）
    - dict：项目内联的板卡段，原样返回（界面表单填写的那份）
    - 字符串：相对 PROFILES_DIR 的文件引用（兼容既有写法）

    只做语法与类型校验，切面校验交给 profile_schema.validate_file。
    路径越界（``..``、绝对路径）一律视为非法。
    """
    if isinstance(board_profile, dict):
        return normalize_inline_board(board_profile)
    ref = (board_profile or "").strip() if isinstance(board_profile, str) else ""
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


def load_profile(project_profile: Any = "") -> dict:
    """加载最终生效的 profile。

    ``project_profile`` 可以是：
    - 空字符串 / None：只返回 defaults
    - dict：项目内联配置（界面表单填写、存在 project.json 里的那份），
      按 defaults → board 段 → 其余键 的顺序深合并
    - 字符串：项目 profile 文件路径（相对或绝对），兼容既有文件层写法

    项目内联/文件里写了 ``board:`` 时按 defaults → 板卡 → 项目 的顺序合并：
    ``board`` 为 dict 时视为内联板卡段，为字符串时视为板卡文件引用，
    板卡层用来放置硬件能力（fps 上限、工作目录、连接凭据等），项目层最后生效。

    缺失、非法或语法错误一律静默回落 defaults，不改变既有解析行为。
    """
    base = _default_profile()
    if isinstance(project_profile, dict):
        override = dict(project_profile)
    elif isinstance(project_profile, str) and project_profile.strip():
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
    else:
        return base

    if not override:
        return base

    board_ref = override.get("board")
    board: dict = {}
    middle_inline = override.get("middle")
    if isinstance(board_ref, dict) or isinstance(middle_inline, dict):
        # 内联板卡段：可能是扁平字段（界面表单）也可能是整层写法，
        # 归一化后作为板卡层合并，不再向文件层找引用
        inline_board = {k: override.pop(k) for k in ("board", "middle", "components", "paths")
                        if isinstance(override.get(k), (dict, list))}
        loaded = normalize_inline_board(inline_board)
        if loaded:
            board = _deep_merge(base, loaded)
            if inline_board.get("name"):
                board["board_name"] = inline_board["name"]
    elif isinstance(board_ref, str) and board_ref.strip():
        # 项目文件里的 board 只是一条引用（"boards/imx728.yaml"），
        # 不能把它合并进结果覆盖板卡的 board 段
        override.pop("board", None)
        loaded = load_board(board_ref)
        if loaded:
            board = _deep_merge(base, loaded)
            # 板卡文件自己的 name 用于追溯，不要覆盖项目名
            if "name" in loaded:
                board["board_name"] = loaded["name"]

    return _deep_merge(board or base, override)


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


# ---------- 判据前置校验开关 ----------
#
# ``oracle_gate`` 控制「确定性判据」是否在 AI 判定前先跑一遍。默认关闭：
# 线上行为完全不变，AI 仍是唯一的判定引擎。
#
# 开启后 oracle 只做**否决**：确定性判据明确不满足时直接判 Fail 并写明原因，
# 不再浪费一次 AI 调用；判据满足或该用例没有对应判据时，照常交给 AI。
# 它永远不产生 Pass —— Pass 只能来自 AI 或人工，避免一个配置项把被测物"放过去"。

ORACLE_GATE_KEY = "oracle_gate"
_ORACLE_GATE_MODES = ("off", "on")


def oracle_gate_mode(profile: dict) -> str:
    """读 oracle_gate 开关，非法值一律按 off 处理（宁可少判，不可误判）。"""
    raw = (profile or {}).get(ORACLE_GATE_KEY)
    if isinstance(raw, bool):
        return "on" if raw else "off"
    mode = str(raw or "").strip().lower()
    return mode if mode in _ORACLE_GATE_MODES else "off"


def oracle_gate_enabled(profile: dict) -> bool:
    return oracle_gate_mode(profile) == "on"


def get_oracle(profile: dict, name: str) -> dict:
    """取 oracles.<name> 的配置段，缺失返回空 dict。"""
    oracles = (profile or {}).get("oracles") or {}
    spec = oracles.get(name)
    return dict(spec) if isinstance(spec, dict) else {}
