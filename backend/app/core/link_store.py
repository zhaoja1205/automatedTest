"""项目关联存储（P1）：links.json 的读写与校验。

位置：runtime/creator_projects/<project_id>/links.json
与 project.json 共用项目级文件锁（锁文件 <project.json>.lock），
读改写全程持锁；写入走 json_store.atomic_write_json。

Link 结构（见 docs/swe1_6_contracts.md §4）：
    {
      "id": "l_1a2b3c4d",
      "from_type": "swe6_case", "from_id": "FUNC_001", "case_version": "v3",
      "to_type": "swe1_req", "to_id": "PREDEV_001-R001",
      "relation": "tests", "source": "manual",
      "created_at": "2026-12-17 10:00:00"
    }
"""
from __future__ import annotations

import os
from datetime import datetime
from uuid import uuid4

from app.core import creator_store, json_store, project_schema


def links_file(project_id: str) -> str:
    return os.path.join(creator_store._project_dir(project_id), "links.json")


def _dedupe_key(link: dict) -> tuple:
    return (
        link.get("from_type"), link.get("from_id"), link.get("case_version") or "",
        link.get("to_type"), link.get("to_id"), link.get("relation") or "tests",
    )


def _normalize_incoming(raw: dict, *, source: str | None = None) -> dict:
    link = dict(raw or {})
    link.setdefault("id", f"l_{uuid4().hex[:8]}")
    link.setdefault("relation", "tests")
    link.setdefault("source", source or "manual")
    if source and "source" not in (raw or {}):
        link["source"] = source
    link.setdefault("case_version", "")
    link.setdefault("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return link


def load_links(project_id: str) -> list[dict]:
    data = json_store.read_json(links_file(project_id), default=None)
    if not isinstance(data, dict):
        return []
    links = data.get("links")
    return links if isinstance(links, list) else []


def list_links(project_id: str, *, from_type: str | None = None,
               from_id: str | None = None, to_type: str | None = None,
               to_id: str | None = None, case_version: str | None = None,
               relation: str | None = None) -> list[dict]:
    """按条件过滤关联（全部条件为 AND；None 表示不过滤）。"""
    out = []
    for link in load_links(project_id):
        if not isinstance(link, dict):
            continue
        if from_type is not None and link.get("from_type") != from_type:
            continue
        if from_id is not None and link.get("from_id") != from_id:
            continue
        if to_type is not None and link.get("to_type") != to_type:
            continue
        if to_id is not None and link.get("to_id") != to_id:
            continue
        if case_version is not None and (link.get("case_version") or "") != case_version:
            continue
        if relation is not None and link.get("relation") != relation:
            continue
        out.append(link)
    return out


def add_links(project_id: str, links: list[dict], *,
              source: str | None = None) -> dict:
    """批量新增关联。

    返回 {"added": [...], "skipped": [...], "total": int}。
    校验失败（validate_link 非空）抛 ValueError（带 errors）；
    与已有 link 完全同键（from_type/from_id/case_version/to_type/to_id/relation）
    的条目跳过，保证重复调用幂等。整批在项目文件锁内完成原子写。
    """
    if not creator_store.get_project(project_id):
        raise ValueError(f"项目不存在: {project_id}")
    incoming = links if isinstance(links, list) else [links]
    errors: list[str] = []
    normalized: list[dict] = []
    for idx, raw in enumerate(incoming):
        link = _normalize_incoming(raw, source=source)
        errs = project_schema.validate_link(link)
        if errs:
            errors.extend(f"[{idx}] {e}" for e in errs)
        else:
            normalized.append(link)
    if errors:
        raise ValueError("关联校验失败: " + "; ".join(errors))

    pf = creator_store._project_file(project_id)
    with json_store.file_lock(pf):
        data = json_store.read_json(links_file(project_id), default=None)
        existing = data.get("links") if isinstance(data, dict) else []
        existing = existing if isinstance(existing, list) else []
        seen = {_dedupe_key(x) for x in existing if isinstance(x, dict)}
        seen_ids = {x.get("id") for x in existing if isinstance(x, dict)}
        added: list[dict] = []
        skipped: list[dict] = []
        for link in normalized:
            key = _dedupe_key(link)
            if key in seen:
                skipped.append(link)
                continue
            if link.get("id") in seen_ids:
                link["id"] = f"l_{uuid4().hex[:8]}"
            seen.add(key)
            seen_ids.add(link.get("id"))
            existing.append(link)
            added.append(link)
        if added:
            json_store.atomic_write_json(links_file(project_id), {"links": existing})
    return {"added": added, "skipped": skipped, "total": len(existing)}


def add_link(project_id: str, link: dict, *, source: str | None = None) -> dict:
    """新增单条关联，返回 {link, created}；已存在同键关联时返回已存在的。"""
    res = add_links(project_id, [link], source=source)
    if res["added"]:
        return {"link": res["added"][0], "created": True}
    return {"link": res["skipped"][0] if res["skipped"] else None, "created": False}


def delete_link(project_id: str, link_id: str) -> bool:
    """按 link id 删除；返回是否删除。"""
    pf = creator_store._project_file(project_id)
    with json_store.file_lock(pf):
        data = json_store.read_json(links_file(project_id), default=None)
        existing = data.get("links") if isinstance(data, dict) else None
        if not isinstance(existing, list):
            return False
        kept = [x for x in existing if not (isinstance(x, dict) and x.get("id") == link_id)]
        if len(kept) == len(existing):
            return False
        json_store.atomic_write_json(links_file(project_id), {"links": kept})
    return True


def delete_links_for_case(project_id: str, from_type: str, from_id: str,
                          case_version: str = "") -> int:
    """删除某条用例的全部关联（用例版本隔离：非空时只删该版本），返回删除条数。"""
    pf = creator_store._project_file(project_id)
    with json_store.file_lock(pf):
        data = json_store.read_json(links_file(project_id), default=None)
        existing = data.get("links") if isinstance(data, dict) else None
        if not isinstance(existing, list):
            return 0
        kept = []
        removed = 0
        for x in existing:
            if not isinstance(x, dict):
                kept.append(x)
                continue
            match = x.get("from_type") == from_type and x.get("from_id") == from_id
            if match and case_version:
                match = (x.get("case_version") or "") == case_version
            if match:
                removed += 1
            else:
                kept.append(x)
        if removed:
            json_store.atomic_write_json(links_file(project_id), {"links": kept})
    return removed


def auto_link(project_id: str) -> dict:
    """按 design_id / arch_id / requirement_id（含降级别名）自动生成 source=auto 关联。

    返回 {"added": int, "skipped": int, "total": int,
          "matched": {"unit": n, "integration": n, "sw": n},
          "unmatched": {"unit": [...], "integration": [...], "sw": [...]}}
    """
    project = creator_store.get_project(project_id)
    if not project:
        raise ValueError(f"项目不存在: {project_id}")
    from app.core import id_chain, trace_uml

    model = trace_uml.build_trace_model(project, links=[])
    req_ids = {r["id"] for r in model["requirements"]}
    arch_ids = {a["id"] for a in model["arch"]}
    detail_ids = {d["id"] for d in model["details"]}

    test_block = project.get("test") or {}
    sw_version = str(test_block.get("active_case_version") or "v1").strip() or "v1"

    incoming: list[dict] = []
    matched = {"unit": 0, "integration": 0, "sw": 0}
    unmatched: dict[str, list[str]] = {"unit": [], "integration": [], "sw": []}

    def _add(from_type: str, from_id: str, case_version: str,
             to_type: str, to_id: str) -> None:
        incoming.append({
            "from_type": from_type, "from_id": from_id,
            "case_version": case_version,
            "to_type": to_type, "to_id": to_id,
            "relation": "tests", "source": "auto",
        })

    unit_block = project.get("unit") or {}
    unit_version = str(unit_block.get("case_version") or sw_version)
    for idx, raw in enumerate(unit_block.get("cases") or [], 1):
        if not isinstance(raw, dict):
            continue
        cid = str(raw.get("case_id") or raw.get("id") or f"UNIT_{idx:03d}").strip()
        design_id = str(raw.get("design_id") or "").strip()
        target = id_chain.resolve_id(project, design_id) if design_id else ""
        if target and target in detail_ids:
            _add("swe4_case", cid, unit_version, "swe3_detail", target)
            matched["unit"] += 1
        else:
            unmatched["unit"].append(cid)

    int_block = project.get("integration") or {}
    int_version = str(int_block.get("case_version") or sw_version)
    for idx, raw in enumerate(int_block.get("cases") or [], 1):
        if not isinstance(raw, dict):
            continue
        cid = str(raw.get("case_id") or raw.get("id") or f"INT_{idx:03d}").strip()
        arch_id = str(raw.get("arch_id") or "").strip()
        target = id_chain.resolve_id(project, arch_id) if arch_id else ""
        if target and target in arch_ids:
            _add("swe5_case", cid, int_version, "swe2_arch", target)
            matched["integration"] += 1
        else:
            unmatched["integration"].append(cid)

    try:
        sw_cases = creator_store.load_test_cases(project_id, sw_version)
    except Exception:
        sw_cases = []
    for idx, raw in enumerate(sw_cases or [], 1):
        if not isinstance(raw, dict):
            continue
        cid = str(raw.get("case_id") or raw.get("case_key") or f"GEN_{idx:03d}").strip()
        raw_req = str(raw.get("requirement_id") or raw.get("req_id") or "").strip()
        resolved = id_chain.resolve_id(project, raw_req) if raw_req else ""
        if resolved and resolved in req_ids:
            _add("swe6_case", cid, sw_version, "swe1_req", resolved)
            matched["sw"] += 1
        elif resolved and resolved in arch_ids:
            _add("swe6_case", cid, sw_version, "swe2_arch", resolved)
            matched["sw"] += 1
        else:
            unmatched["sw"].append(cid)

    if incoming:
        res = add_links(project_id, incoming, source="auto")
    else:
        res = {"added": [], "skipped": [], "total": len(load_links(project_id))}
    return {
        "added": len(res["added"]),
        "skipped": len(res["skipped"]),
        "total": len(load_links(project_id)),
        "matched": matched,
        "unmatched": unmatched,
    }
