"""P2 阶段状态：六阶段各自状态 + 上游提醒/门禁消息。

规则：
- 每个阶段的状态只由该阶段**自身数据**决定（disabled/empty/partial/ready/blocked）；
- 上游未就绪只产生消息：trace_policy=loose → warnings；strict → gate_messages；
- disabled 的阶段固定为 disabled，不参与 overall；
- 执行类阶段（swe4/swe5/swe6）不因上游为空而 blocked（阶段独立）。

返回结构见 backend/docs/swe1_6_contracts.md。
"""
from __future__ import annotations

import os
from typing import Any

from app.core import project_schema as ps
from app.core.id_chain import has_req_id
from app.core.trace_uml import _collect_details, _disabled_component_ids, is_traceable_requirement

# 直接上游依赖（只用于产生提示，不阻断自身状态）
_UPSTREAM: dict[str, tuple[str, ...]] = {
    "swe1": (),
    "swe2": ("swe1",),
    "swe3": ("swe2",),
    "swe4": ("swe2",),
    "swe5": ("swe4",),
    "swe6": ("swe4",),
}

_STAGE_LABEL = {
    "swe1": "SWE1",
    "swe2": "SWE2",
    "swe3": "SWE3",
    "swe4": "SWE4",
    "swe5": "SWE5",
    "swe6": "SWE6",
}


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _stage_swe1(aspice: dict) -> dict:
    reqs = [r for r in ((aspice.get("swe1") or {}).get("requirements") or [])
            if isinstance(r, dict)]
    traceable = [r for r in reqs if is_traceable_requirement(r)]
    stats = {"requirements_total": len(reqs),
             "requirements_traceable": len(traceable)}
    if not reqs:
        status = "empty"
    elif traceable and len(traceable) == len(reqs):
        status = "ready"
    else:
        status = "partial"
    return {"status": status, "stats": stats}


def _stage_swe2(aspice: dict) -> dict:
    swe2 = aspice.get("swe2") or {}
    mappings = [m for m in (swe2.get("mappings") or []) if isinstance(m, dict)]
    disabled = _disabled_component_ids(swe2)
    valid = [m for m in mappings
             if has_req_id(m.get("swe1_id"))
             and _norm(m.get("component_id")) not in disabled]
    stats = {"mappings_total": len(mappings), "mappings_valid": len(valid)}
    if not mappings:
        status = "empty"
    elif valid and len(valid) == len(mappings):
        status = "ready"
    else:
        status = "partial"
    return {"status": status, "stats": stats}


def _stage_swe3(aspice: dict) -> dict:
    swe3 = aspice.get("swe3") or {}
    design_ids: set[str] = set()
    for mod in swe3.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        for cls in mod.get("classes") or []:
            if not isinstance(cls, dict):
                continue
            did = _norm(cls.get("design_id"))
            if did:
                design_ids.add(did)
            for fn in cls.get("functions") or []:
                if isinstance(fn, dict) and _norm(fn.get("design_id")):
                    design_ids.add(_norm(fn.get("design_id")))
        for fn in mod.get("functions") or []:
            if isinstance(fn, dict) and _norm(fn.get("design_id")):
                design_ids.add(_norm(fn.get("design_id")))
    _rows, details = _collect_details(swe3)
    stats = {"design_items": len(design_ids), "trace_rows": len(details)}
    if design_ids:
        status = "ready"
    else:
        status = "empty"
    return {"status": status, "stats": stats}


def _binding_stage(project: dict, key: str, label: str) -> dict:
    raw = project.get(key)
    binding = ps.normalize_binding(raw)
    root = binding["test_root"]
    warnings: list[str] = []
    if not raw or not binding["enabled"]:
        return {"status": "empty",
                "stats": {"bound": False, "test_root": root},
                "warnings": warnings}
    if not root:
        return {"status": "empty",
                "stats": {"bound": False, "test_root": ""},
                "warnings": warnings}
    if not os.path.isdir(root):
        warnings.append(f"{label} 绑定的测试目录不存在: {root}")
        return {"status": "blocked",
                "stats": {"bound": True, "test_root": root},
                "warnings": warnings}
    return {"status": "ready",
            "stats": {"bound": True, "test_root": root},
            "warnings": warnings}


def _stage_swe6(project: dict, links: list[dict] | None) -> dict:
    total = 0
    project_id = project.get("project_id")
    if project_id:
        try:
            from app.core import creator_store
            total = len(creator_store.load_test_cases(project_id))
        except Exception:
            total = 0
    linked_ids: set[str] = set()
    for link in links or []:
        if not isinstance(link, dict):
            continue
        if link.get("from_type") == "swe6_case" and _norm(link.get("from_id")):
            linked_ids.add(_norm(link.get("from_id")))
    stats = {"cases_total": total, "cases_linked": len(linked_ids)}
    status = "ready" if total > 0 else "empty"
    return {"status": status, "stats": stats}


def compute_stage_status(project: dict, links: list[dict] | None = None) -> dict:
    """计算统一项目六阶段状态。project/links 仅读，不改写。"""
    project = project if isinstance(project, dict) else {}
    aspice = project.get("aspice") or {}
    scope = ps.normalize_scope(project.get("scope"), legacy_infer=True)
    trace_policy = ps.normalize_trace_policy(project.get("trace_policy"))

    stages: dict[str, dict] = {}
    for stage in ps.STAGES:
        enabled = bool((scope.get(stage) or {}).get("enabled"))
        if not enabled:
            stages[stage] = {
                "enabled": False,
                "entry": (scope.get(stage) or {}).get("entry", "project"),
                "status": "disabled",
                "stats": {},
                "warnings": [],
                "gate_messages": [],
            }
            continue

        own_warnings: list[str] = []
        if stage == "swe1":
            info = _stage_swe1(aspice)
        elif stage == "swe2":
            info = _stage_swe2(aspice)
        elif stage == "swe3":
            info = _stage_swe3(aspice)
        elif stage == "swe4":
            info = _binding_stage(project, "unit", "SWE4")
        elif stage == "swe5":
            info = _binding_stage(project, "integration", "SWE5")
        else:
            info = _stage_swe6(project, links)

        own_warnings.extend(info.get("warnings") or [])

        upstream_messages: list[str] = []
        for dep in _UPSTREAM.get(stage, ()):
            dep_item = stages.get(dep) or {}
            if not dep_item.get("enabled"):
                continue
            if dep_item.get("status") != "ready":
                upstream_messages.append(
                    f"上游 {_STAGE_LABEL.get(dep, dep.upper())} 未就绪"
                    f"（当前状态：{dep_item.get('status')}），本阶段仍可独立继续。")

        entry = {"enabled": True,
                 "entry": (scope.get(stage) or {}).get("entry", "project"),
                 "status": info["status"],
                 "stats": info.get("stats") or {},
                 "warnings": list(own_warnings),
                 "gate_messages": []}
        if trace_policy == "strict":
            entry["gate_messages"] = upstream_messages
        else:
            entry["warnings"] = entry["warnings"] + upstream_messages
        stages[stage] = entry

    enabled_stages = [s for s in ps.STAGES if stages[s]["enabled"]]
    completed = [s for s in enabled_stages if stages[s]["status"] == "ready"]
    missing = [s for s in enabled_stages if stages[s]["status"] != "ready"]
    return {
        "project_id": project.get("project_id", ""),
        "trace_policy": trace_policy,
        "stages": stages,
        "overall": {
            "enabled": enabled_stages,
            "completed": completed,
            "missing": missing,
        },
    }
