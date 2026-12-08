"""ASPICE 溯源图 — 从 project.json 派生 OR → R → A → D 四级 ID 溯源模型。

数据来源（全部已存在，用户无需额外录入）：
    aspice.swe1.requirements[]               or_id / req_id / content / sw_req_desc
    aspice.swe2.mappings[]                   swe1_id → swe2_id / component_id
    aspice.swe2.components[]                 enabled 开关
    aspice.swe3.composition.composition_rows swe1_id / swe2_id / swe3_ids
    aspice.swe3.modules[].classes[].functions[]  design_id / name / intro

排除规则（SWE.2 中取消 / NA 的需求不进溯源表）：
    1. req_id 为 NA / 空 / 占位符（id_chain.has_req_id 为 False）
    2. review_status == "note"（回灌的说明行，不是可追溯需求）
    3. software_mark 为 删除 / Del / Deselect 等取消标记
    4. 需求挂的组件在 SWE.2 里 enabled=False（用户主动选择不体现）
    5. 映射行 swe1_id 悬空（SWE.1 里已不存在）

门禁：SWE.1/2/3 三层都有有效数据才 ready，否则返回缺失原因。
"""

from __future__ import annotations

from typing import Any, Iterable

from app.core.id_chain import has_req_id, parse_req_id

# software_mark 中表示「需求已取消 / 不再体现」的取值（中英文兼容）
_CANCEL_MARKS = {
    "删除", "已删除", "取消", "已取消", "不实现", "不体现",
    "deleted", "delete", "del", "deselect", "deselected",
    "cancel", "canceled", "cancelled", "removed", "na", "n/a",
}

_NOTE_STATUS = "note"


# ────────────────────── 排除判定 ──────────────────────

def _norm(value: Any) -> str:
    return str(value or "").strip()


def _is_cancelled_mark(mark: Any) -> bool:
    """software_mark 是否表示取消。空值不算取消（回灌未填口径视为保留）。"""
    m = _norm(mark).lower()
    return bool(m) and m in _CANCEL_MARKS


def is_traceable_requirement(req: dict) -> bool:
    """单条 SWE.1 需求是否应进入溯源表。"""
    if not has_req_id(req.get("req_id")):
        return False
    if _norm(req.get("review_status")).lower() == _NOTE_STATUS:
        return False
    if _is_cancelled_mark(req.get("software_mark")):
        return False
    return True


def _disabled_component_ids(swe2: dict) -> set[str]:
    """SWE.2 中被用户关掉「体现在文档中」的组件 ID 集合。"""
    out: set[str] = set()
    for c in swe2.get("components") or []:
        if not isinstance(c, dict):
            continue
        v = c.get("enabled")
        disabled = False
        if v is not None:
            if isinstance(v, str):
                disabled = v.strip().lower() in ("false", "0", "no", "off")
            else:
                disabled = not bool(v)
        if disabled:
            cid = _norm(c.get("id") or c.get("component_id"))
            if cid:
                out.add(cid)
    return out


# ────────────────────── 门禁 ──────────────────────

def check_ready(project: dict) -> dict:
    """检查 SWE.1/2/3 三层是否都具备出图条件。

    返回 {"ready": bool, "missing": [层名], "messages": [中文提示], "stats": {...}}。
    """
    aspice = (project or {}).get("aspice") or {}
    swe1 = aspice.get("swe1") or {}
    swe2 = aspice.get("swe2") or {}
    swe3 = aspice.get("swe3") or {}

    reqs = swe1.get("requirements") or []
    traceable = [r for r in reqs if isinstance(r, dict) and is_traceable_requirement(r)]
    mappings = swe2.get("mappings") or []
    disabled = _disabled_component_ids(swe2)
    valid_maps = [
        m for m in mappings
        if isinstance(m, dict)
        and has_req_id(m.get("swe1_id"))
        and _norm(m.get("component_id")) not in disabled
    ]
    _rows, details = _collect_details(swe3)

    missing: list[str] = []
    messages: list[str] = []
    if not traceable:
        missing.append("swe1")
        messages.append("SWE.1 没有可追溯需求（需求 ID 均为 NA / 说明行 / 已取消），请先完成需求分析并确认需求 ID。")
    if not valid_maps:
        missing.append("swe2")
        messages.append("SWE.2 没有有效映射，请先在 SWE.2 步骤生成 SWE.1→SWE.2 映射表（已取消或 NA 的需求不会参与）。")
    if not details:
        missing.append("swe3")
        messages.append("SWE.3 没有详细设计明细，请先完成模块详细设计后再生成溯源图。")

    return {
        "ready": not missing,
        "missing": missing,
        "messages": messages,
        "stats": {
            "swe1_traceable": len(traceable),
            "swe1_total": len(reqs),
            "swe2_mappings": len(valid_maps),
            "swe3_details": len(details),
        },
    }


# ────────────────────── 模型构建 ──────────────────────

def _parse_swe2_ids(raw: Any) -> list[str]:
    """composition_rows.swe2_id 可能是 "ID component" 形式，取第一个 token。"""
    text = _norm(raw)
    if not text:
        return []
    return [text.split()[0]] if text.split() else []


def _split_swe3_ids(raw: Any) -> list[str]:
    text = _norm(raw)
    if not text:
        return []
    parts = [p.strip() for p in text.replace("；", ";").split(";")]
    return [p for p in parts if p]


def _collect_details(swe3: dict) -> tuple[list[dict], list[dict]]:
    """返回 (composition_rows, details)。

    details 每项：{id, kind, name, intro, req_id, arch_id, component, module_slug}
    kind ∈ class / function
    """
    comp = swe3.get("composition") or {}
    rows = comp.get("composition_rows") or []
    if not isinstance(rows, list):
        rows = []

    # design_id → 元信息（名字 / 简介 / 模块）
    meta: dict[str, dict] = {}
    for mod in swe3.get("modules") or []:
        if not isinstance(mod, dict):
            continue
        slug = _norm(mod.get("slug"))
        for cls in mod.get("classes") or []:
            if not isinstance(cls, dict):
                continue
            cid = _norm(cls.get("design_id"))
            if cid:
                meta[cid] = {"kind": "class", "name": _norm(cls.get("class_name")),
                             "intro": _norm(cls.get("description")), "module_slug": slug}
            for fn in cls.get("functions") or []:
                if not isinstance(fn, dict):
                    continue
                fid = _norm(fn.get("design_id"))
                if fid:
                    meta[fid] = {"kind": "function", "name": _norm(fn.get("name")),
                                 "intro": _norm(fn.get("intro")), "module_slug": slug}
        # 模块级函数（不在类里的）
        for fn in mod.get("functions") or []:
            if not isinstance(fn, dict):
                continue
            fid = _norm(fn.get("design_id"))
            if fid:
                meta[fid] = {"kind": "function", "name": _norm(fn.get("name")),
                             "intro": _norm(fn.get("intro")), "module_slug": slug}

    seen: set[tuple[str, str, str]] = set()
    details: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        req_id = _norm(row.get("swe1_id"))
        arch_ids = _parse_swe2_ids(row.get("swe2_id"))
        arch_id = arch_ids[0] if arch_ids else ""
        component = _norm(row.get("component"))
        for did in _split_swe3_ids(row.get("swe3_ids")):
            key = (req_id, arch_id, did)
            if key in seen:
                continue
            seen.add(key)
            m = meta.get(did, {})
            details.append({
                "id": did,
                "kind": m.get("kind") or ("class" if "-class-" in did else "function"),
                "name": m.get("name") or "",
                "intro": m.get("intro") or "",
                "req_id": req_id,
                "arch_id": arch_id,
                "component": component,
                "module_slug": m.get("module_slug") or "",
            })
    details.sort(key=lambda d: (d["req_id"], d["arch_id"], d["id"]))
    return rows, details


def build_trace_model(project: dict) -> dict:
    """构建 OR → R → A → D 溯源模型。

    返回：
        {
          ready, missing, messages,
          or_nodes:      [{id, reqs:[req_id]}],
          requirements:  [{id, or_id, text, title, cancelled:False}],
          arch:          [{id, req_id, component_id, component}],
          details:       [{id, kind, name, intro, req_id, arch_id, component}],
          excluded_requirements: [req_id]   # 被排除的需求（NA/取消/note）
          excluded_components:   [component_id]
          orphan_arch_ids:       [swe2_id]  # 映射指向不存在的需求
          coverage: {...}
        }
    """
    gate = check_ready(project)
    aspice = (project or {}).get("aspice") or {}
    swe1 = aspice.get("swe1") or {}
    swe2 = aspice.get("swe2") or {}
    swe3 = aspice.get("swe3") or {}

    disabled = _disabled_component_ids(swe2)

    reqs_out: list[dict] = []
    excluded_reqs: list[str] = []
    req_ids: set[str] = set()
    or_map: dict[str, dict] = {}
    for req in swe1.get("requirements") or []:
        if not isinstance(req, dict):
            continue
        rid = _norm(req.get("req_id"))
        if not is_traceable_requirement(req):
            if rid:
                excluded_reqs.append(rid)
            continue
        if rid in req_ids:
            continue
        req_ids.add(rid)
        or_id = _norm(req.get("or_id")) or parse_req_id(rid)[0]
        text = _norm(req.get("content"))
        title = _norm(req.get("sw_req_desc")) or (text[:60].replace("\n", " "))
        reqs_out.append({"id": rid, "or_id": or_id, "text": text, "title": title,
                         "cancelled": False})
        or_map.setdefault(or_id, {"id": or_id, "reqs": []})["reqs"].append(rid)

    arch_out: list[dict] = []
    seen_arch: set[str] = set()
    # 排除的映射按原因分桶，便于前端统计展示（都不是数据错误）：
    #   mapping_to_cancelled — 指向的需求被排除（NA / note 说明行 / 已取消）
    #   mapping_to_disabled  — 组件 enabled=False
    mapping_to_cancelled: list[str] = []
    mapping_to_disabled: list[str] = []
    for m in swe2.get("mappings") or []:
        if not isinstance(m, dict):
            continue
        swe1_id = _norm(m.get("swe1_id"))
        swe2_id = _norm(m.get("swe2_id"))
        if not swe1_id or not swe2_id:
            continue
        comp_id = _norm(m.get("component_id"))
        if comp_id in disabled:
            if swe2_id not in mapping_to_disabled:
                mapping_to_disabled.append(swe2_id)
            continue
        if not has_req_id(swe1_id):
            if swe2_id not in mapping_to_cancelled:
                mapping_to_cancelled.append(swe2_id)
            continue
        if swe1_id not in req_ids:
            if swe2_id not in mapping_to_cancelled:
                mapping_to_cancelled.append(swe2_id)
            continue
        if swe2_id in seen_arch:
            continue
        seen_arch.add(swe2_id)
        arch_out.append({
            "id": swe2_id,
            "req_id": swe1_id,
            "component_id": comp_id,
            "component": _norm(m.get("component")),
        })

    arch_ids = {a["id"] for a in arch_out}
    _rows, raw_details = _collect_details(swe3)
    details_out: list[dict] = []
    for d in raw_details:
        if d["req_id"] not in req_ids:
            continue
        if d["arch_id"] and d["arch_id"] not in arch_ids:
            # 组件被关掉 / 映射不存在，这条 D 不体现
            continue
        details_out.append(d)

    detail_reqs = {d["req_id"] for d in details_out}
    arch_reqs = {a["req_id"] for a in arch_out}
    coverage = {
        "requirements_total": len(reqs_out),
        "requirements_with_arch": len(arch_reqs & req_ids),
        "requirements_with_detail": len(detail_reqs & req_ids),
        "arch_total": len(arch_out),
        "detail_total": len(details_out),
        "excluded_requirements": len(excluded_reqs),
        "excluded_components": len(disabled),
        "mappings_to_cancelled": len(mapping_to_cancelled),
        "mappings_to_disabled": len(mapping_to_disabled),
    }

    return {
        "ready": gate["ready"],
        "missing": gate["missing"],
        "messages": gate["messages"],
        "or_nodes": list(or_map.values()),
        "requirements": reqs_out,
        "arch": arch_out,
        "details": details_out,
        "excluded_requirements": excluded_reqs,
        "excluded_components": sorted(disabled),
        "mapping_to_cancelled_ids": mapping_to_cancelled,
        "mapping_to_disabled_ids": mapping_to_disabled,
        "coverage": coverage,
    }


# ────────────────────── PlantUML 输出 ──────────────────────

_ID_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-.:/ ")


def _esc(text: str) -> str:
    """PlantUML 节点文本转义。

    ID 里的 `_` `-` `.` 都是正常字符，直接原样保留；只有 PlantUML 会当
    标记符解析的字符才转义，避免 `PRE_001` 被加反斜杠。
    """
    t = _norm(text).replace("\n", " ")[:80]
    return "".join(ch if ch in _ID_SAFE else ("\\" + ch if ch in "*[]{}|\"<>" else ch)
                   for ch in t)


_LABEL_MAX = 60          # 需求描述展示的最大字符数（换行后总长）
_LABEL_LINE = 24         # 每行字符数，超出折行


def _display_width(ch: str) -> int:
    """CJK / 全角字符按 2 个宽度计，用于折行。"""
    return 2 if ord(ch) > 0x2E7F else 1


def _wrap(desc: str, line_w: int = _LABEL_LINE) -> list[str]:
    """按视觉宽度折行；ASCII 单词尽量不拆开。"""
    lines: list[str] = []
    cur, cur_w = "", 0
    for ch in desc:
        w = _display_width(ch)
        if cur_w + w > line_w and cur:
            lines.append(cur)
            cur, cur_w = ch, w
        else:
            cur += ch
            cur_w += w
    if cur:
        lines.append(cur)
    return lines


def _req_label(req: dict) -> str:
    """需求节点标签：`ID` 换行 `描述`（按宽度折行），一眼看出源头需求做什么。

    PlantUML mindmap 里节点文本用字面 `\\n` 分行；描述过长时折成多行，
    避免节点被拉成一个超长条。
    """
    desc = _norm(req.get("text")) or _norm(req.get("title"))
    desc = " ".join(desc.replace("\n", " ").replace("\r", " ").split())
    if not desc:
        return req["id"]
    if len(desc) > _LABEL_MAX:
        desc = desc[:_LABEL_MAX] + "…"
    return req["id"] + "\\n" + "\\n".join(_wrap(desc))


def to_mindmap(model: dict, level: str = "arch", *, with_desc: bool = True) -> str:
    """生成左右展开的溯源 mindmap。

    level:
        req    — OR → R
        arch   — OR → R → A
        detail — OR → R → A → D（明细可能上千行，调用方应限制并提示）
    with_desc:
        True  — R 节点带需求描述（`PRE_001-R001 支持 YUV 输出`）
        False — 只显示 ID，图更紧凑
    """
    if level not in ("req", "arch", "detail"):
        raise ValueError(f"未知层级: {level}")

    by_req_arch: dict[str, list[dict]] = {}
    for a in model.get("arch") or []:
        by_req_arch.setdefault(a["req_id"], []).append(a)
    by_arch_detail: dict[str, list[dict]] = {}
    for d in model.get("details") or []:
        if d.get("arch_id"):
            by_arch_detail.setdefault(d["arch_id"], []).append(d)

    reqs_by_or: dict[str, list[dict]] = {}
    for r in model.get("requirements") or []:
        reqs_by_or.setdefault(r["or_id"], []).append(r)

    lines = ["@startmindmap", "skinparam backgroundColor #FFFFFF",
             f"title ASPICE 溯源图 ({level})"]
    for or_id in sorted(reqs_by_or):
        lines.append(f"* {_esc(or_id)}")
        for r in reqs_by_or[or_id]:
            lines.append(f"** {_esc(_req_label(r) if with_desc else r['id'])}")
            if level == "req":
                continue
            for a in by_req_arch.get(r["id"], []):
                lines.append(f"*** {_esc(a['id'])}")
                if level != "detail":
                    continue
                for d in by_arch_detail.get(a["id"], []):
                    label = d["id"] + (f" ({d['name']})" if d.get("name") else "")
                    lines.append(f"**** {_esc(label)}")
    lines.append("@endmindmap")
    return "\n".join(lines)


# ────────────────────── 静态 Sankey SVG ──────────────────────

def _svg_text(x: float, y: float, text: str, *, size: int = 11,
              anchor: str = "start", color: str = "#1f2937") -> str:
    esc = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
            f'text-anchor="{anchor}" font-family="Consolas, \'Microsoft YaHei\', monospace">'
            f'{esc}</text>')


def to_sankey_static(model: dict, *, max_rows: int = 60) -> str:
    """四列静态 Sankey 图：OR | R | A | D。

    列宽固定，行高 18px；节点绘成矩形并画连线。
    节点超过 max_rows 时截断并在标题提示。
    """
    reqs = model.get("requirements") or []
    arch = model.get("arch") or []
    details = model.get("details") or []
    ors = model.get("or_nodes") or []

    trunc_note = ""
    if len(reqs) > max_rows:
        trunc_note = f"（仅展示前 {max_rows} 条，共 {len(reqs)} 条）"
        reqs = reqs[:max_rows]
        keep_req = {r["id"] for r in reqs}
        arch = [a for a in arch if a["req_id"] in keep_req]
        keep_arch = {a["id"] for a in arch}
        details = [d for d in details if d.get("arch_id") in keep_arch]

    row_h = 18
    col_x = [20, 340, 660, 980]
    col_w = [300, 300, 300, 300]
    pad_top = 60
    height = max(len(reqs), len(arch), len(details), 1) * row_h + pad_top + 40
    width = col_x[-1] + col_w[-1] + 20

    ry = {r["id"]: pad_top + i * row_h for i, r in enumerate(reqs)}
    ay = {a["id"]: pad_top + i * row_h for i, a in enumerate(arch)}
    dy = {d["id"]: pad_top + i * row_h for i, d in enumerate(details)}

    out: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" style="background:#fff">',
        _svg_text(col_x[0], 24, "OR", size=13, color="#1a56db"),
        _svg_text(col_x[1], 24, "SWE.1 需求", size=13, color="#1a56db"),
        _svg_text(col_x[2], 24, "SWE.2 组件", size=13, color="#1a56db"),
        _svg_text(col_x[3], 24, "SWE.3 详设", size=13, color="#1a56db"),
        _svg_text(col_x[0], 42, trunc_note, size=10, color="#b45309"),
    ]

    # 连线
    for a in arch:
        y1 = ry.get(a["req_id"])
        y2 = ay.get(a["id"])
        if y1 is None or y2 is None:
            continue
        x1, x2 = col_x[1] + col_w[1] - 4, col_x[2]
        out.append(f'<path d="M {x1} {y1 + 8} C {(x1 + x2) / 2} {y1 + 8}, '
                   f'{(x1 + x2) / 2} {y2 + 8}, {x2} {y2 + 8}" fill="none" '
                   f'stroke="#93c5fd" stroke-width="1"/>')
    for d in details:
        y1 = ay.get(d.get("arch_id") or "")
        y2 = dy.get(d["id"])
        if y1 is None or y2 is None:
            continue
        x1, x2 = col_x[2] + col_w[2] - 4, col_x[3]
        out.append(f'<path d="M {x1} {y1 + 8} C {(x1 + x2) / 2} {y1 + 8}, '
                   f'{(x1 + x2) / 2} {y2 + 8}, {x2} {y2 + 8}" fill="none" '
                   f'stroke="#c7d2fe" stroke-width="1"/>')

    # 节点
    def _node(x: float, y: float, text: str, fill: str, color: str = "#1f2937") -> None:
        out.append(f'<rect x="{x}" y="{y}" width="{col_w[0]}" height="16" rx="3" '
                   f'fill="{fill}" stroke="#e5e7eb"/>')
        out.append(_svg_text(x + 6, y + 12, text[:46], size=10, color=color))

    for o in ors:
        if o["id"] in ry or any(r["or_id"] == o["id"] for r in reqs):
            y = next((ry[r["id"]] for r in reqs if r["or_id"] == o["id"]), None)
            if y is not None:
                _node(col_x[0], y, o["id"], "#fef3c7")
    for r in reqs:
        _node(col_x[1], ry[r["id"]], r["id"], "#eff6ff")
    for a in arch:
        _node(col_x[2], ay[a["id"]], f"{a['id']} ({a['component']})", "#f5f3ff")
    for d in details:
        _node(col_x[3], dy[d["id"]], d["id"], "#f0fdf4")

    out.append("</svg>")
    return "\n".join(out)


# ────────────────────── 覆盖矩阵数据 ──────────────────────

def build_coverage_matrix(model: dict) -> dict:
    """覆盖矩阵：行=SWE.1 需求，列=SWE.2 组件。

    单元格：2 = 已落地到 SWE.3，1 = 仅到 SWE.2，0 = 无映射
    """
    components: dict[str, str] = {}
    for a in model.get("arch") or []:
        components.setdefault(a["component_id"], a["component"])
    detail_keys = {(d["req_id"], d["arch_id"]) for d in model.get("details") or []}

    rows: list[dict] = []
    for r in model.get("requirements") or []:
        cells: dict[str, int] = {}
        for a in model.get("arch") or []:
            if a["req_id"] != r["id"]:
                continue
            cid = a["component_id"]
            level = 2 if (r["id"], a["id"]) in detail_keys else 1
            cells[cid] = max(cells.get(cid, 0), level)
        rows.append({"req_id": r["id"], "title": r["title"],
                     "or_id": r["or_id"], "cells": cells})

    cols = [{"id": cid, "name": components.get(cid, cid)}
            for cid in sorted(components)]
    return {"columns": cols, "rows": rows}


def render_coverage_svg(matrix: dict, *, max_rows: int = 120) -> str:
    """把覆盖矩阵渲染成 SVG（表格式，一屏看完断链）。"""
    cols = matrix.get("columns") or []
    rows = matrix.get("rows") or []
    trunc = ""
    if len(rows) > max_rows:
        trunc = f"（仅展示前 {max_rows} / {len(rows)} 行）"
        rows = rows[:max_rows]

    id_w, cell_w, title_w = 300, 62, 320
    head_h, row_h = 46, 20
    width = id_w + len(cols) * cell_w + title_w
    height = head_h + max(len(rows), 1) * row_h + 30

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" style="background:#fff">',
           _svg_text(10, 22, "SWE.1 需求", size=12, color="#1a56db")]
    for i, c in enumerate(cols):
        out.append(_svg_text(id_w + i * cell_w + cell_w / 2, 22,
                             c["id"], size=11, anchor="middle", color="#1a56db"))
        out.append(_svg_text(id_w + i * cell_w + cell_w / 2, 38,
                             c["name"][:8], size=9, anchor="middle", color="#6b7280"))
    out.append(_svg_text(id_w + len(cols) * cell_w + 8, 22, "需求简述" + trunc,
                         size=12, color="#1a56db"))

    for ri, r in enumerate(rows):
        y = head_h + ri * row_h
        out.append(_svg_text(10, y + 14, r["req_id"], size=10))
        for ci, c in enumerate(cols):
            v = r["cells"].get(c["id"], 0)
            cx = id_w + ci * cell_w + cell_w / 2
            if v == 2:
                out.append(f'<circle cx="{cx}" cy="{y + 8}" r="5" fill="#16a34a"/>')
            elif v == 1:
                out.append(f'<circle cx="{cx}" cy="{y + 8}" r="5" fill="none" '
                           f'stroke="#f59e0b" stroke-width="1.6"/>')
            else:
                out.append(_svg_text(cx, y + 12, "-", size=10, anchor="middle",
                                     color="#d1d5db"))
        out.append(_svg_text(id_w + len(cols) * cell_w + 8, y + 14,
                             r["title"][:34], size=10, color="#4b5563"))

    out.append(_svg_text(id_w + len(cols) * cell_w + 8, height - 10,
                         "● 已到 SWE.3    ○ 仅到 SWE.2    - 无映射",
                         size=10, color="#6b7280"))
    out.append("</svg>")
    return "\n".join(out)
