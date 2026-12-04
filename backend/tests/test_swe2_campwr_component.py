"""SWE.2 组件骨架必须包含 A009 Campwr（与 SWE.3 的 9 模块骨架对齐）。

背景：SWE.3 的 default_swe3 默认就有 A009 Campwr，但 SWE.2 的默认组件
（creator_store._default_aspice）只有 A001~A008，前端直接渲染
aspice.swe2.components，导致 SWE.2 UI 上缺 Campwr 章节，
而导出 docx 时 _build_swe2_context 又会按 _COMPONENTS 自动补 A009 ——
UI 和文档不一致。
"""
from __future__ import annotations

from app.core import arch_generator, creator_store


def _ids(comps: list[dict]) -> list[str]:
    return [c.get("id") for c in comps]


def test_default_aspice_has_campwr():
    aspice = creator_store._default_aspice()
    ids = _ids(aspice["swe2"]["components"])
    assert ids == ["A001", "A002", "A003", "A004",
                   "A005", "A006", "A007", "A008", "A009"]
    comp = aspice["swe2"]["components"][-1]
    assert comp["name"] == "Campwr"
    assert comp["function_desc"]


def test_default_component_ids_match_swe2_skeleton():
    """默认组件与导出骨架 _COMPONENTS 的 ID 集合一致（不多不少）。"""
    aspice = creator_store._default_aspice()
    default_ids = set(_ids(aspice["swe2"]["components"]))
    assert default_ids == set(arch_generator._COMPONENTS)


def test_default_swe3_still_has_campwr():
    aspice = creator_store._default_aspice()
    ids = [m.get("component_id") for m in aspice["swe3"]["modules"]]
    assert "A009" in ids


def test_migrate_swe2_appends_missing_campwr():
    swe2 = {"components": [
        {"id": "A001", "name": "Serializer", "model": "MAX96717F"},
        {"id": "A002", "name": "Deserializer"},
    ]}
    out = creator_store._migrate_swe2(swe2)
    ids = _ids(out["components"])
    assert ids == ["A001", "A002"] + [
        "A003", "A004", "A005", "A006", "A007", "A008", "A009",
    ]
    campwr = out["components"][-1]
    assert campwr["id"] == "A009"
    assert campwr["name"] == "Campwr"
    assert "function_desc" in campwr
    # 已有组件数据不被覆盖
    assert out["components"][0]["model"] == "MAX96717F"


def test_migrate_swe2_keeps_existing_campwr():
    swe2 = {"components": [
        {"id": "A009", "name": "Campwr", "model": "MPQ5864",
         "enabled": False, "function_desc": "用户手填"},
    ]}
    out = creator_store._migrate_swe2(swe2)
    campwr = [c for c in out["components"] if c["id"] == "A009"]
    assert len(campwr) == 1
    assert campwr[0]["model"] == "MPQ5864"
    assert campwr[0]["enabled"] is False
    assert campwr[0]["function_desc"] == "用户手填"


def test_migrate_swe2_no_components_creates_skeleton():
    out = creator_store._migrate_swe2({})
    assert _ids(out["components"]) == list(arch_generator._COMPONENTS)


def test_migrate_swe2_keeps_user_custom_component():
    swe2 = {"components": [
        {"id": "A001", "name": "Serializer"},
        {"id": "A010", "name": "Custom"},
    ]}
    out = creator_store._migrate_swe2(swe2)
    ids = _ids(out["components"])
    # 已有组件保持原有相对顺序，缺失骨架组件追加，之后才是用户自定义组件
    assert ids[0] == "A001"
    assert set(arch_generator._COMPONENTS).issubset(set(ids))
    assert ids.count("A010") == 1
    assert "A010" not in arch_generator._COMPONENTS
    assert len(ids) == len(arch_generator._COMPONENTS) + 1
