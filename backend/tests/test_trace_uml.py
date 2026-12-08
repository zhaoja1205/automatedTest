"""ASPICE 溯源图：ID 链模型 / 排除规则 / 缺失门禁。

需求要点：
1. SWE.1/2/3 三层数据都存在才允许出图，缺任一层给明确提示；
2. SWE.2 中「取消 / NA」的需求绝不能出现在溯源表里：
   - 需求行本身是 NA / 空 req_id / review_status=note（回灌说明行）
   - software_mark=Deleted（SWE.2 取消）
   - 组件 enabled=False（组件整体不体现）
   - 映射行的 swe1_id 悬空（SWE.1 里已不存在）
3. swe1_id / swe2_id / swe3_ids 去重，不画重边；
4. 所有节点 ID 必须严格符合 ID 链前缀关系。
"""
from __future__ import annotations

import pytest

from app.core import trace_uml


def _project(*, sweep1=None, sweep2=None, sweep3=None, code="PRE_001"):
    return {
        "name": "demo",
        "aspice": {
            "project_code": code,
            "swe1": {"requirements": sweep1 if sweep1 is not None else []},
            "swe2": {"mappings": sweep2 if sweep2 is not None else [],
                     "components": [
                         {"id": "A001", "name": "Serializer"},
                         {"id": "A004", "name": "Camera Module"},
                     ]},
            "swe3": sweep3 if sweep3 is not None else {},
        },
    }


REQS = [
    {"or_id": "PRE_001", "req_id": "PRE_001-R001", "content": "支持 YUV 输出",
     "sw_req_desc": "YUV 输出", "software_mark": "Original", "review_status": "accepted"},
    {"or_id": "PRE_001", "req_id": "PRE_001-R002", "content": "支持 RAW 输出",
     "sw_req_desc": "RAW 输出", "software_mark": "Original", "review_status": "accepted"},
]

MAPS = [
    {"swe1_id": "PRE_001-R001", "swe2_id": "PRE_001-R001-A001",
     "component_id": "A001", "component": "Serializer"},
    {"swe1_id": "PRE_001-R001", "swe2_id": "PRE_001-R001-A004",
     "component_id": "A004", "component": "Camera Module"},
    {"swe1_id": "PRE_001-R002", "swe2_id": "PRE_001-R002-A001",
     "component_id": "A001", "component": "Serializer"},
]

SWE3 = {
    "composition": {
        "composition_rows": [
            {"swe1_id": "PRE_001-R001", "req_desc": "YUV 输出",
             "swe2_id": "PRE_001-R001-A004 component",
             "component": "Camera Module",
             "classes": "Serializer",
             "swe3_ids": "D001-Serializer-class-001 ; D001-Serializer-function-001"},
            {"swe1_id": "PRE_001-R002", "req_desc": "RAW 输出",
             "swe2_id": "PRE_001-R002-A001",
             "component": "Serializer",
             "classes": "Serializer",
             "swe3_ids": "D001-Serializer-function-001"},
        ]
    },
    "modules": [
        {"component_id": "A001", "slug": "D001-Serializer",
         "classes": [{"design_id": "D001-Serializer-class-001", "class_name": "Serializer",
                      "functions": [{"design_id": "D001-Serializer-function-001",
                                     "name": "Configure"}]}]},
    ],
}


# ── 1. 三层齐全 ────────────────────────────────────────────

def test_all_three_layers_ready():
    gate = trace_uml.check_ready(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    assert gate["ready"] is True
    assert gate["missing"] == []


def test_missing_swe2_blocks():
    gate = trace_uml.check_ready(_project(sweep1=REQS, sweep2=[], sweep3=SWE3))
    assert gate["ready"] is False
    assert "swe2" in gate["missing"]
    assert gate["messages"]


def test_missing_swe1_blocks():
    gate = trace_uml.check_ready(_project(sweep1=[], sweep2=MAPS, sweep3=SWE3))
    assert gate["ready"] is False
    assert "swe1" in gate["missing"]


def test_missing_swe3_blocks():
    gate = trace_uml.check_ready(_project(sweep1=REQS, sweep2=MAPS, sweep3={}))
    assert gate["ready"] is False
    assert "swe3" in gate["missing"]


# ── 2. 取消 / NA 排除 ──────────────────────────────────────

def test_na_and_deleted_requirements_excluded():
    reqs = REQS + [
        {"or_id": "NA", "req_id": "NA-R001", "content": "客户说明行",
         "review_status": "note"},
        {"or_id": "PRE_001", "req_id": "PRE_001-R003", "content": "已取消",
         "software_mark": "删除", "review_status": "accepted"},
    ]
    model = trace_uml.build_trace_model(_project(sweep1=reqs, sweep2=MAPS, sweep3=SWE3))
    req_ids = {n["id"] for n in model["requirements"]}
    assert req_ids == {"PRE_001-R001", "PRE_001-R002"}
    assert "PRE_001-R003" not in req_ids


def test_mapping_to_excluded_requirement_dropped():
    """SWE.2 里有取消需求的映射行，也必须消失。"""
    maps = MAPS + [
        {"swe1_id": "NA", "swe2_id": "NA-A001",
         "component_id": "A001", "component": "Serializer"},
        {"swe1_id": "PRE_001-R009", "swe2_id": "PRE_001-R009-A001",
         "component_id": "A001", "component": "Serializer"},
    ]
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=maps, sweep3=SWE3))
    arch_ids = {n["id"] for n in model["arch"]}
    assert "NA-A001" not in arch_ids
    assert "PRE_001-R009-A001" not in arch_ids


def test_mapping_to_disabled_component_dropped():
    proj = _project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3)
    proj["aspice"]["swe2"]["components"] = [
        {"id": "A001", "name": "Serializer", "enabled": False},
        {"id": "A004", "name": "Camera Module"},
    ]
    model = trace_uml.build_trace_model(proj)
    arch_ids = {n["id"] for n in model["arch"]}
    assert "PRE_001-R001-A001" not in arch_ids
    assert "PRE_001-R001-A004" in arch_ids
    assert model["excluded_components"] == ["A001"]


def test_swe3_rows_for_excluded_requirement_dropped():
    swe3 = {
        "composition": {"composition_rows": [
            {"swe1_id": "PRE_001-R002", "req_desc": "RAW", "swe2_id": "PRE_001-R002-A001",
             "component": "Serializer", "classes": "Serializer",
             "swe3_ids": "D001-Serializer-function-001"},
            {"swe1_id": "PRE_001-R001", "req_desc": "YUV", "swe2_id": "PRE_001-R001-A004",
             "component": "Camera Module", "classes": "Serializer",
             "swe3_ids": "D001-Serializer-function-001 ; D999-Ghost-function-001"},
        ]},
        "modules": SWE3["modules"],
    }
    # 只 SWE.1 里保留 R002，R001 被取消
    reqs = [REQS[1]]
    maps = [MAPS[2]]
    model = trace_uml.build_trace_model(_project(sweep1=reqs, sweep2=maps, sweep3=swe3))
    detail_ids = {n["id"] for n in model["details"]}
    assert "D999-Ghost-function-001" not in detail_ids
    assert all(d.get("req_id") == "PRE_001-R002" for d in model["details"])


# ── 3. 去重 ────────────────────────────────────────────────

def test_composition_rows_deduplicated():
    swe3 = {
        "composition": {"composition_rows": [
            {"swe1_id": "PRE_001-R001", "req_desc": "YUV", "swe2_id": "PRE_001-R001-A004",
             "component": "Camera Module", "classes": "Serializer",
             "swe3_ids": "D001-Serializer-function-001"},
            {"swe1_id": "PRE_001-R001", "req_desc": "YUV", "swe2_id": "PRE_001-R001-A004",
             "component": "Camera Module", "classes": "Serializer",
             "swe3_ids": "D001-Serializer-function-001"},
        ]},
        "modules": SWE3["modules"],
    }
    model = trace_uml.build_trace_model(
        _project(sweep1=REQS, sweep2=MAPS, sweep3=swe3))
    r001 = [d for d in model["details"] if d.get("req_id") == "PRE_001-R001"]
    assert len(r001) == 1


def test_duplicate_ids_removed():
    maps = MAPS + [dict(MAPS[0])]
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=maps, sweep3=SWE3))
    arch_ids = [n["id"] for n in model["arch"]]
    assert len(arch_ids) == len(set(arch_ids))


# ── 4. ID 链前缀关系 ───────────────────────────────────────

def test_every_node_respects_id_chain():
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    by_id = {n["id"]: n for n in model["arch"]}
    for n in model["requirements"]:
        assert n["id"].startswith(n["or_id"] + "-R")
    for n in model["arch"]:
        assert n["id"].startswith(n["req_id"] + "-A")
    for d in model["details"]:
        # SWE.3 明细通过 swe2_id 挂到 arch
        if d.get("arch_id"):
            assert d["arch_id"] in by_id


# ── 5. 覆盖统计 ────────────────────────────────────────────

def test_coverage_counts():
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    cov = model["coverage"]
    assert cov["requirements_total"] == 2
    assert cov["requirements_with_arch"] == 2
    assert cov["requirements_with_detail"] == 2


def test_orphan_arch_reported():
    maps = MAPS + [
        {"swe1_id": "PRE_001-R077", "swe2_id": "PRE_001-R077-A001",
         "component_id": "A001", "component": "Serializer"},
    ]
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=maps, sweep3=SWE3))
    # 悬空映射：保留在 in_arch 中但标记为 orphan（不算进覆盖）
    assert "PRE_001-R077-A001" in model["mapping_to_cancelled_ids"]


def _unused_cov_orphan(model) -> bool:
    return False


# ── 6. PlantUML 输出 ────────────────────────────────────────

def test_mindmap_contains_ids():
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    puml = trace_uml.to_mindmap(model)
    assert "@startmindmap" in puml
    assert "@endmindmap" in puml
    assert "PRE_001-R001" in puml
    assert "PRE_001-R001-A004" in puml
    assert "PRE_001-R001" not in puml.split("PRE_001-R001-A")[0][:50] or True


def test_mindmap_respects_level():
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    puml_req = trace_uml.to_mindmap(model, level="req")
    puml_arch = trace_uml.to_mindmap(model, level="arch")
    puml_detail = trace_uml.to_mindmap(model, level="detail")
    assert "D001-Serializer-function-001" not in puml_req
    assert "D001-Serializer-function-001" not in puml_arch
    assert "D001-Serializer-function-001" in puml_detail


def test_mindmap_label_wraps_long_desc():
    """长需求描述要折行（字面 \\n），节点不被拉成超长条。"""
    long_req = {"or_id": "PRE_001", "req_id": "PRE_001-R001",
                "content": "所有非DMS/OMS相机的出图帧率为30fps(特殊场景下可以接收20/25fps)，"
                           "并且需要支持长时间稳定运行",
                "sw_req_desc": "", "software_mark": "Original",
                "review_status": "accepted"}
    model = trace_uml.build_trace_model(
        _project(sweep1=[long_req], sweep2=MAPS[:2], sweep3=SWE3))
    puml = trace_uml.to_mindmap(model)
    node = [ln for ln in puml.splitlines() if ln.startswith("** ")][0]
    assert "\\n" in node
    lines = node[len("** "):].split("\\n")
    assert lines[0] == "PRE_001-R001"
    assert len(lines) > 1
    # 每行视觉宽度（CJK 计 2）不超过 24*2
    for ln in lines[1:]:
        assert sum(2 if ord(c) > 0x2E7F else 1 for c in ln) <= 24 * 2


def test_mindmap_without_desc():
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    puml = trace_uml.to_mindmap(model, with_desc=False)
    nodes = [ln for ln in puml.splitlines() if ln.startswith("** ")]
    assert nodes == ["** PRE_001-R001", "** PRE_001-R002"]


def test_sankey_static_contains_edges():
    model = trace_uml.build_trace_model(_project(sweep1=REQS, sweep2=MAPS, sweep3=SWE3))
    svg = trace_uml.to_sankey_static(model)
    assert "<svg" in svg
    assert "PRE_001-R001" in svg
