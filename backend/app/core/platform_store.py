"""SWE.6 平台模板存储（P5）。

位置：runtime/platforms/<name>/
    platform.yaml      # 元信息 + 引用 / defaults
    board.yaml         # 板卡事实
    criteria.yaml      # criterion_mapping / oracles / semantic_hints
    case_templates/    # 用例模板库（JSON：<category>-<id>.json）

与 runtime/profiles 不重复存放：平台模板是「从哪些 profile/板卡/判据起步」的
打包引用，新建项目时复制到项目 test.criteria，之后项目独立演进不受平台变更影响。
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from typing import Any

import yaml

BASE_DIR = os.path.join("runtime", "platforms")

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,63}$")
PENDING_MARK = "<★需实测>"


def validate_name(name: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(name, str) or not name.strip():
        errors.append("平台名称不能为空")
    elif not _NAME_RE.match(name.strip()):
        errors.append("平台名称只能包含字母、数字、下划线和连字符")
    return errors


def _platform_dir(name: str) -> str:
    return os.path.join(BASE_DIR, name)


def _read_yaml(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def _write_yaml(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    os.replace(tmp, path)


def _pending_fields(node: Any, prefix: str = "") -> list[str]:
    """递归找出仍是 ★ 占位的字段路径（物理事实缺失提示，不编造）。"""
    out: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            out.extend(_pending_fields(value, f"{prefix}.{key}" if prefix else key))
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            out.extend(_pending_fields(value, f"{prefix}[{idx}]"))
    elif isinstance(node, str) and node.strip() == PENDING_MARK:
        out.append(prefix)
    return out


def _template_filename(tpl: dict) -> str:
    category = re.sub(r"[^A-Za-z0-9_\-]", "_", str(tpl.get("category") or "other"))
    tid = re.sub(r"[^A-Za-z0-9_\-]", "_", str(tpl.get("id") or "default"))
    return f"{category}-{tid}.json"


def _normalize_template(tpl: dict) -> dict:
    out = dict(tpl or {})
    out.setdefault("id", "default")
    out.setdefault("category", "functional")
    out.setdefault("name", "")
    out.setdefault("generator", out["category"])
    out.setdefault("params", {})
    out.setdefault("requirement_tags", [])
    out.setdefault("version", 1)
    return out


def list_platforms() -> list[dict]:
    """列出全部平台模板摘要。"""
    os.makedirs(BASE_DIR, exist_ok=True)
    result: list[dict] = []
    for name in sorted(os.listdir(BASE_DIR)):
        d = os.path.join(BASE_DIR, name)
        pf = os.path.join(d, "platform.yaml")
        if not os.path.isdir(d) or not os.path.isfile(pf):
            continue
        meta = _read_yaml(pf)
        templates = _load_templates(d)
        result.append({
            "name": name,
            "description": meta.get("description", ""),
            "updated_at": meta.get("updated_at", ""),
            "board_name": (meta.get("board") if isinstance(meta.get("board"), dict) else
                           _read_yaml(os.path.join(d, "board.yaml"))).get("name", ""),
            "case_template_count": len(templates),
            "case_categories": sorted({t.get("category", "") for t in templates if t.get("category")}),
        })
    return result


def _load_templates(platform_dir: str) -> list[dict]:
    tdir = os.path.join(platform_dir, "case_templates")
    out: list[dict] = []
    if not os.path.isdir(tdir):
        return out
    for fn in sorted(os.listdir(tdir)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(tdir, fn), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                out.append(_normalize_template(data))
        except (OSError, json.JSONDecodeError):
            continue
    return out


def get_platform(name: str) -> dict | None:
    d = _platform_dir(name)
    pf = os.path.join(d, "platform.yaml")
    if not os.path.isfile(pf):
        return None
    meta = _read_yaml(pf)
    board = meta.get("board")
    if not isinstance(board, dict):
        board = _read_yaml(os.path.join(d, "board.yaml"))
    criteria = meta.get("criteria")
    if not isinstance(criteria, dict):
        criteria = _read_yaml(os.path.join(d, "criteria.yaml"))
    templates = _load_templates(d)
    pending = _pending_fields(board) + _pending_fields(criteria)
    return {
        "name": name,
        "description": meta.get("description", ""),
        "board": board,
        "criteria": criteria,
        "case_templates": templates,
        "defaults": meta.get("defaults") if isinstance(meta.get("defaults"), dict) else {},
        "case_templates_map": meta.get("case_templates")
        if isinstance(meta.get("case_templates"), dict) else {},
        "pending_fields": pending,
        "updated_at": meta.get("updated_at", ""),
    }


def save_platform(name: str, payload: dict) -> dict:
    """创建/覆盖保存平台模板。"""
    errors = validate_name(name)
    if errors:
        raise ValueError("；".join(errors))
    payload = payload if isinstance(payload, dict) else {}
    d = _platform_dir(name)
    os.makedirs(d, exist_ok=True)

    board = payload.get("board")
    board = board if isinstance(board, dict) else {}
    criteria = payload.get("criteria")
    criteria = criteria if isinstance(criteria, dict) else {}
    defaults = payload.get("defaults")
    defaults = defaults if isinstance(defaults, dict) else {}

    _write_yaml(os.path.join(d, "board.yaml"), board)
    _write_yaml(os.path.join(d, "criteria.yaml"), criteria)

    # 用例模板
    tdir = os.path.join(d, "case_templates")
    if os.path.isdir(tdir):
        shutil.rmtree(tdir)
    os.makedirs(tdir, exist_ok=True)
    templates: list[dict] = []
    for raw in payload.get("case_templates") or []:
        if not isinstance(raw, dict):
            continue
        tpl = _normalize_template(raw)
        templates.append(tpl)
        with open(os.path.join(tdir, _template_filename(tpl)), "w", encoding="utf-8") as f:
            json.dump(tpl, f, ensure_ascii=False, indent=2)

    case_map = {}
    for tpl in templates:
        case_map.setdefault(tpl["category"], tpl["id"])

    meta = {
        "name": name,
        "description": str(payload.get("description") or ""),
        "board": "board.yaml",
        "criteria": "criteria.yaml",
        "defaults": defaults,
        "case_templates": case_map,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_yaml(os.path.join(d, "platform.yaml"), meta)
    return get_platform(name) or {}


def delete_platform(name: str) -> bool:
    d = _platform_dir(name)
    if os.path.isdir(d):
        shutil.rmtree(d)
        return True
    return False


def project_criteria_from_platform(platform: dict) -> dict:
    """把平台 board/criteria 组装成项目内联判据（test.criteria 形状）。"""
    criteria: dict = {}
    src = platform.get("criteria") or {}
    for key, value in src.items():
        criteria[key] = value
    board = platform.get("board") or {}
    if board:
        criteria["board"] = board
    defaults = platform.get("defaults") or {}
    ssh_host = defaults.get("ssh_host")
    if ssh_host and isinstance(criteria.get("board"), dict):
        criteria["board"].setdefault("host", ssh_host)
    return criteria
