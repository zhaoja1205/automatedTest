#!/usr/bin/env python3
"""统一项目迁移脚本：扫描 runtime/creator_projects，输出并可选写入 scope 等统一字段。

默认只读（dry-run）不写任何文件。
`--apply`（P1 启用）：为旧项目写入 scope / trace_policy / unit / integration /
id_aliases，写盘前备份 project.json，写盘走原子写 + 项目锁，重复执行幂等；
不修改 project_type、不重编已有 ID、不做同名项目合并。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core import project_schema as ps  # noqa: E402
from app.core import json_store  # noqa: E402

_UNIFIED_KEYS = ("scope", "trace_policy", "unit", "integration", "id_aliases")


def _has_aspice_data(project: dict) -> bool:
    aspice = project.get("aspice")
    if not isinstance(aspice, dict):
        return False
    if project.get("project_type") == "aspice":
        return True
    if aspice.get("project_code"):
        return True
    swe1 = aspice.get("swe1") or {}
    swe2 = aspice.get("swe2") or {}
    return bool(swe1.get("requirements") or swe1.get("topology")
                or swe1.get("kpi") or swe1.get("risks")
                or swe2.get("mappings"))


def _has_test_data(project: dict) -> bool:
    return project.get("project_type") == "test" or isinstance(project.get("test"), dict)


def plan_project(project: dict) -> dict:
    """为单个项目计算建议值（纯函数，不改入参）。"""
    existing_scope = project.get("scope")
    scope_kept = isinstance(existing_scope, dict) and bool(existing_scope)

    if scope_kept:
        scope = ps.normalize_scope(existing_scope, legacy_infer=True)
    else:
        flags = {s: False for s in ps.STAGES}
        if _has_aspice_data(project):
            flags["swe1"] = flags["swe2"] = flags["swe3"] = True
        unit = project.get("unit") if isinstance(project.get("unit"), dict) else {}
        integ = project.get("integration") if isinstance(project.get("integration"), dict) else {}
        if unit.get("enabled") or unit.get("test_root"):
            flags["swe4"] = True
        if integ.get("enabled") or integ.get("test_root"):
            flags["swe5"] = True
        if _has_test_data(project):
            flags["swe6"] = True
        scope = ps.normalize_scope({s: {"enabled": v} for s, v in flags.items()},
                                   legacy_infer=True)

    policy = project.get("trace_policy")
    trace_policy = policy if policy in ps.TRACE_POLICIES else "loose"

    return {
        "project_id": project.get("project_id", ""),
        "name": project.get("name", ""),
        "project_type": project.get("project_type", ""),
        "scope": scope,
        "scope_kept": scope_kept,
        "trace_policy": trace_policy,
        "unit": ps.normalize_binding(project.get("unit")),
        "integration": ps.normalize_binding(project.get("integration")),
    }


def _load_projects(base_dir: str) -> list[dict]:
    out: list[dict] = []
    base = Path(base_dir)
    if not base.is_dir():
        return out
    for name in sorted(os.listdir(base)):
        pf = base / name / "project.json"
        if not pf.is_file():
            continue
        try:
            data = json.loads(pf.read_text(encoding="utf-8"))
        except Exception as exc:
            out.append({"project_id": name, "name": "", "_error": str(exc)})
            continue
        data.setdefault("project_id", name)
        out.append(data)
    return out


def find_merge_candidates(projects: list[dict]) -> list[dict]:
    """同名 aspice + test 项目对：只报告，不合并。"""
    by_name: dict[str, dict[str, str]] = {}
    for p in projects:
        name = str(p.get("name") or "").strip().lower()
        if not name:
            continue
        ptype = p.get("project_type") or ""
        if ptype not in ("aspice", "test"):
            continue
        by_name.setdefault(name, {})[ptype] = p.get("project_id", "")
    pairs: list[dict] = []
    for name, ids in sorted(by_name.items()):
        if "aspice" in ids and "test" in ids:
            pairs.append({"name": name, "aspice": ids["aspice"], "test": ids["test"]})
    return pairs


def build_report(base_dir: str) -> dict:
    projects = _load_projects(base_dir)
    plans = []
    for p in projects:
        if "_error" in p:
            plans.append({"project_id": p.get("project_id", ""), "error": p["_error"]})
            continue
        plans.append(plan_project(p))
    return {
        "base_dir": os.path.abspath(base_dir),
        "project_count": len(plans),
        "projects": plans,
        "merge_candidates": find_merge_candidates(projects),
    }


def _project_file(base_dir: str, project_id: str) -> Path:
    return Path(base_dir) / project_id / "project.json"


def _target_fields(project: dict, plan: dict) -> dict:
    """计算要写入的统一字段值（保留已有合法值）。"""
    out = {
        "scope": plan["scope"],
        "trace_policy": plan["trace_policy"],
        "unit": plan["unit"],
        "integration": plan["integration"],
        "id_aliases": ps.normalize_id_aliases(project.get("id_aliases")),
    }
    return out


def apply_project(base_dir: str, project: dict, plan: dict, *,
                  timestamp: str, backup: bool = True) -> dict:
    """为单个项目写入统一字段（原地改 project 字典 + 写盘）。

    返回 {"project_id", "changed": bool, "backup": str|None}。
    已有字段值与目标一致时不写盘、不备份（幂等）。
    """
    pid = project.get("project_id") or ""
    if not pid:
        return {"project_id": "", "changed": False, "backup": None, "error": "缺少 project_id"}
    target = _target_fields(project, plan)
    changed = any(project.get(k) != v for k, v in target.items())
    if not changed:
        return {"project_id": pid, "changed": False, "backup": None}

    pf = _project_file(base_dir, pid)
    bak_path = None
    with json_store.file_lock(str(pf)):
        if backup and pf.is_file():
            bak = pf.with_name(f"project.json.bak-{timestamp}")
            if not bak.exists():
                shutil.copy2(pf, bak)
            bak_path = str(bak)
        project.update(target)
        json_store.atomic_write_json(str(pf), project)
    return {"project_id": pid, "changed": True, "backup": bak_path}


def apply_all(base_dir: str, *, backup: bool = True) -> dict:
    """对所有项目执行迁移；返回 {"applied": [...], "skipped": [...], "merge_candidates": [...]}。"""
    projects = _load_projects(base_dir)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    applied, skipped, errors = [], [], []
    for p in projects:
        if "_error" in p:
            errors.append({"project_id": p.get("project_id", ""), "error": p["_error"]})
            continue
        plan = plan_project(p)
        try:
            res = apply_project(base_dir, p, plan, timestamp=timestamp, backup=backup)
        except Exception as exc:  # noqa: BLE001
            errors.append({"project_id": p.get("project_id", ""), "error": str(exc)})
            continue
        if res["changed"]:
            applied.append(res)
        else:
            skipped.append({"project_id": res["project_id"]})
    return {
        "applied": applied,
        "skipped": skipped,
        "errors": errors,
        "merge_candidates": find_merge_candidates(projects),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="统一项目迁移（默认 dry-run，--apply 写盘）")
    parser.add_argument("--base-dir", default="runtime/creator_projects")
    parser.add_argument("--apply", action="store_true", help="写入 scope 等统一字段（写前备份）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args(argv)

    if args.apply:
        result = apply_all(args.base_dir)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"扫描目录: {os.path.abspath(args.base_dir)}")
            print(f"已更新: {len(result['applied'])}，跳过（无需变更）: {len(result['skipped'])}，"
                  f"失败: {len(result['errors'])}")
            for item in result["applied"]:
                print(f"- 更新 {item['project_id']}（备份 {item['backup'] or '无'}）")
            for item in result["errors"]:
                print(f"- 失败 {item['project_id']}: {item['error']}", file=sys.stderr)
            print(f"同名候选对: {len(result['merge_candidates'])}（不自动合并）")
        return 1 if result["errors"] else 0

    report = build_report(args.base_dir)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"扫描目录: {report['base_dir']}")
        print(f"项目数量: {report['project_count']}")
        for p in report["projects"]:
            if "error" in p:
                print(f"- {p['project_id']}: 读取失败 {p['error']}")
                continue
            enabled = [s for s, v in p["scope"].items() if v.get("enabled")]
            kept = "（保留已有 scope）" if p["scope_kept"] else ""
            print(f"- {p['project_id']} [{p['project_type'] or '无类型'}] "
                  f"{p['name']} → {','.join(enabled) or '无'} | "
                  f"policy={p['trace_policy']}{kept}")
        print(f"同名候选对: {len(report['merge_candidates'])}")
        for c in report["merge_candidates"]:
            print(f"  * {c['name']}: aspice={c['aspice']} / test={c['test']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
