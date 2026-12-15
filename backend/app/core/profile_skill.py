"""项目 skill 包：把一个项目的配置事实打成一个目录，一键导入成 profile 草稿。

包格式（``projects/<名>/`` 或任意目录）：

    skill.yaml         # 必需：元信息 + 指向同目录的事实文件
    board.yaml         # 可选：板卡事实（连接、组件、实测 mask 位）
    criteria.yaml      # 可选：判据阈值
    defaults.yaml      # 可选：项目级默认覆盖

``skill.yaml`` 结构::

    name: chery
    board: board.yaml          # 相对包目录，或 boards/<名>.yaml 这样的层引用
    criteria: criteria.yaml
    defaults: defaults.yaml
    inherit: defaults          # 生成的项目 profile 继承谁

设计边界：只搬事实，不猜事实。``usable_mask_positions`` 这类物理事实如果包
里没写，导入结果会登记进 ``pending_fields``，不会编一个出来。
"""
from __future__ import annotations

import os
from typing import Any

import yaml

PENDING_MARK = "<★需实测>"

SKILL_FILE = "skill.yaml"

# 物理事实：包里没有就只能实测，不能编
_PHYSICAL_KEYS = ("usable_mask_positions", "mask_positions")

# skill.yaml 里认识的元信息键；其余键原样并入 defaults 覆盖
_META_KEYS = ("name", "board", "criteria", "defaults", "inherit", "description")


def _read_yaml_file(path: str) -> Any:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return None


def load_skill_dir(path: str) -> dict:
    """读取包目录，返回 {meta, board, criteria, defaults, warnings}。

    缺 skill.yaml → ValueError；引用的文件缺失 → 记 warning 不阻断。
    """
    if not os.path.isdir(path):
        raise ValueError(f"项目 skill 包不是目录：{path}")

    skill_path = os.path.join(path, SKILL_FILE)
    if not os.path.isfile(skill_path):
        raise ValueError(f"缺少 {SKILL_FILE}：{path}")

    try:
        with open(skill_path, encoding="utf-8") as f:
            meta = yaml.safe_load(f)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{SKILL_FILE} 解析失败：{exc}")
    if not isinstance(meta, dict) or not meta:
        raise ValueError(f"{SKILL_FILE} 顶层必须是非空映射")

    warnings: list[str] = []
    loaded: dict[str, Any] = {}

    for key in ("board", "criteria", "defaults"):
        ref = meta.get(key)
        if not isinstance(ref, str) or not ref.strip():
            loaded[key] = None
            continue
        ref = ref.strip()
        # 允许写层引用（boards/xxx.yaml）或包内相对文件名
        target = os.path.join(path, ref)
        if not os.path.isfile(target):
            warnings.append(f"引用的 {key} 文件不存在：{ref}")
            loaded[key] = None
            continue
        data = _read_yaml_file(target)
        if not isinstance(data, dict):
            warnings.append(f"{key} 文件不是映射：{ref}")
            loaded[key] = None
            continue
        loaded[key] = data

    loaded["meta"] = meta
    loaded["warnings"] = warnings
    loaded["name"] = str(meta.get("name") or os.path.basename(path.rstrip(os.sep)))
    return loaded


def build_import(loaded: dict) -> dict:
    """把包内容整理成可落草稿的 {board, project, pending_fields, issues}。"""
    from app.core import profile_schema

    meta = loaded.get("meta") or {}
    warnings = list(loaded.get("warnings") or [])
    issues: list[dict] = []
    pending: list[str] = []

    name = loaded.get("name") or "draft"
    inherit = str(meta.get("inherit") or "defaults")

    board_data: dict | None = None
    raw_board = loaded.get("board")
    if isinstance(raw_board, dict):
        board_data = profile_schema.normalize_board_profile(raw_board, fallback_name=name)
        for key in _PHYSICAL_KEYS:
            if key not in board_data:
                pending.append(key)
            elif isinstance(board_data[key], list) and not board_data[key]:
                pending.append(key)
            elif isinstance(board_data[key], dict) and not board_data[key]:
                pending.append(key)

    # 判据：criteria.yaml 与 skill.yaml 顶层其它键合并
    criteria: dict = {}
    if isinstance(loaded.get("criteria"), dict):
        criteria = dict(loaded["criteria"])
    # criteria.yaml 允许直接写 criterion_mapping / oracles，也允许把全部键平铺
    if "criterion_mapping" not in criteria and "oracles" not in criteria:
        criteria = {"criterion_mapping": criteria}
    for key in ("criterion_mapping", "oracles"):
        if isinstance(criteria.get(key), dict) and not criteria[key]:
            criteria.pop(key)

    project: dict = {"inherit": inherit, "name": name}
    if isinstance(loaded.get("defaults"), dict):
        project.update(loaded["defaults"])
    project["inherit"] = inherit
    project["name"] = name
    project.update(criteria)
    for key, val in meta.items():
        if key in _META_KEYS:
            continue
        project[key] = val

    if board_data is not None:
        # 生成项目 profile 时把板卡内容内联，避免依赖某个 boards 文件
        project["board"] = board_data

    # 包内声明了待实测项，就沿用；否则用扫描结果
    declared = meta.get("pending_fields")
    if isinstance(declared, list):
        pending = [str(x) for x in declared]
    pending = sorted(set(pending))

    return {
        "board": board_data,
        "project": project,
        "pending_fields": pending,
        "issues": issues,
        "warnings": warnings,
    }
