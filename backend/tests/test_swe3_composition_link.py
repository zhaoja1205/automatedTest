"""SWE.3 第 3 章「模块构成追溯表」与 SWE.2 关联。

需求：SWE.3 3.2 表 从 SWE.2 映射派生，并把 SWE.3 各模块已维护的类 / 设计 ID
回填到「功能模块图中的类 / SWE.3」两列；用户已手工编辑的这两列在重新派
生时不能被覆盖。
"""
from __future__ import annotations

from app.core.arch_sections_swe3 import build_composition_from_swe2


def _swe2():
    # 真实数据形态：swe2_id 是映射行 ID（PREDEV_001-R001-A001），组件用 component_id 单独标注
    return {
        "mappings": [
            {"swe1_id": "R001", "description": "Serializer 上电初始化",
             "swe2_id": "R001-A001", "component_id": "A001", "component": "Serializer"},
            {"swe1_id": "R002", "description": "Deserializer 链路管理",
             "swe2_id": "R002-A002", "component_id": "A002", "component": "Deserializer"},
        ],
    }


def _modules():
    return [
        {"component_id": "A001", "name": "Serializer", "classes": [
            {"design_id": "D001-Serializer-class-001", "class_name": "CNvMDevice",
             "functions": [{"design_id": "D001-Serializer-function-001", "name": "Init"}]},
            {"design_id": "D001-Serializer-class-002", "class_name": "CNvMSerializer"},
        ], "functions": [{"design_id": "D001-Serializer-function-010", "name": "ParseDevBlkCDI"}]},
        {"component_id": "A002", "name": "Deserializer", "classes": [], "functions": []},
    ]


def _row(rows, swe2_id):
    return next(r for r in rows if r["swe2_id"] == swe2_id)


def test_rows_follow_swe2_mappings():
    rows = build_composition_from_swe2(_swe2())
    assert [r["swe2_id"] for r in rows] == ["R001-A001", "R002-A002"]
    assert rows[0]["swe1_id"] == "R001"
    assert rows[0]["component"] == "Serializer"


def test_classes_and_ids_filled_from_modules():
    rows = build_composition_from_swe2(_swe2(), _modules())
    r1 = _row(rows, "R001-A001")
    assert "CNvMDevice" in r1["classes"]
    assert "CNvMSerializer" in r1["classes"]
    assert "D001-Serializer-class-001" in r1["swe3_ids"]
    assert "D001-Serializer-class-002" in r1["swe3_ids"]
    assert "D001-Serializer-function-001" in r1["swe3_ids"]
    assert "D001-Serializer-function-010" in r1["swe3_ids"]
    # 没有类的模块：两列保持空
    r2 = _row(rows, "R002-A002")
    assert r2["classes"] == ""
    assert r2["swe3_ids"] == ""


def test_without_modules_keeps_placeholder():
    rows = build_composition_from_swe2(_swe2())
    assert _row(rows, "R001-A001")["classes"] == ""
    assert _row(rows, "R001-A001")["swe3_ids"] == ""


def test_existing_user_edits_preserved():
    existing = [
        {"swe1_id": "R001", "req_desc": "Serializer 上电初始化", "swe2_id": "R001-A001",
         "component": "Serializer", "classes": "用户手写的类", "swe3_ids": "用户手写ID"},
        {"swe1_id": "R002", "req_desc": "Deserializer 链路管理", "swe2_id": "R002-A002",
         "component": "Deserializer", "classes": "", "swe3_ids": ""},
    ]
    rows = build_composition_from_swe2(_swe2(), _modules(), existing)
    r1 = _row(rows, "R001-A001")
    # 用户值排在前面，模块派生值作为补充追加在后
    assert r1["classes"].startswith("用户手写的类")
    assert "CNvMDevice" in r1["classes"]
    assert r1["swe3_ids"] == "用户手写ID"
    # 空着的行仍然按模块回填
    r2 = _row(rows, "R002-A002")
    assert r2["classes"] == ""


def test_existing_empty_classes_get_filled():
    existing = [
        {"swe2_id": "R001-A001", "classes": "", "swe3_ids": ""},
    ]
    rows = build_composition_from_swe2(_swe2(), _modules(), existing)
    assert "CNvMDevice" in _row(rows, "R001-A001")["classes"]


def test_rows_follow_swe2_order_even_if_existing_reordered():
    existing = [
        {"swe2_id": "R002-A002", "classes": "用户B", "swe3_ids": "IDB"},
        {"swe2_id": "R001-A001", "classes": "用户A", "swe3_ids": "IDA"},
        {"swe2_id": "A999", "classes": "孤儿", "swe3_ids": "ORPHAN"},
    ]
    rows = build_composition_from_swe2(_swe2(), _modules(), existing)
    assert [r["swe2_id"] for r in rows] == ["R001-A001", "R002-A002"]
    assert _row(rows, "R001-A001")["classes"].startswith("用户A")
    assert _row(rows, "R002-A002")["classes"].startswith("用户B")


def test_module_of_swe3_does_not_leak_across_components():
    rows = build_composition_from_swe2(_swe2(), _modules())
    # A002 没有类，不能拿到 A001 的
    assert "CNvMDevice" not in _row(rows, "R002-A002")["classes"]


def test_realistic_module_shape_with_name_fallback():
    """类项如果没有 class_name 但用 name 字段也要能取到。"""
    modules = [{"component_id": "A001", "classes": [
        {"design_id": "D001-x-class-001", "name": "CNvMFallback"},
    ]}]
    rows = build_composition_from_swe2(_swe2(), modules)
    assert "CNvMFallback" in _row(rows, "R001-A001")["classes"]
