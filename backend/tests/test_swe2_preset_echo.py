"""SWE.2 有预设值的字段在读时补齐，前端输入框可直接回显。"""
from app.core import arch_sections, creator_store


def _project(**meta):
    return {
        "name": "Pangu_001",
        "meta": meta,
        "aspice": {"project_code": "Pangu_001", "swe2": {"components": [], "mappings": []}},
    }


def test_migrate_fills_swe2_presets_for_empty_project():
    project = _project(doc_version="V2.0", modifier="alice")
    swe2 = project["aspice"]["swe2"]
    creator_store._migrate_project_inplace(project)

    ov = swe2["overview"]
    assert "Pangu_001" in ov["purpose"]
    assert ov["scope"] == arch_sections.DEFAULT_OVERVIEW_SCOPE
    assert ov["terms"] and ov["assumptions"] and ov["project_assumptions"]
    assert any("Pangu_001_SOW" in r.get("name", "") for r in ov["ref_docs"])

    assert swe2["software_design"]["intro"] == arch_sections.DEFAULT_SOFTWARE_DESIGN_INTRO
    assert swe2["software_design"]["external_iface_intro"] == arch_sections.DEFAULT_EXTERNAL_IFACE_INTRO
    assert swe2["software_design"]["internal_iface_intro"] == arch_sections.DEFAULT_INTERNAL_IFACE_INTRO
    # 模块图源码必须保持空：空表示沿用模板自带架构图
    assert swe2["software_design"]["module_diagram_plantuml"] == ""

    assert swe2["resources"]["memory_summary"] == arch_sections.DEFAULT_RESOURCES_MEMORY_SUMMARY
    assert swe2["resources"]["cpu_summary"] == arch_sections.DEFAULT_RESOURCES_CPU_SUMMARY
    assert swe2["alternative_arch"] == arch_sections.DEFAULT_ALTERNATIVE_ARCH

    assert swe2["integration"]["order"] == arch_sections.DEFAULT_INTEGRATION_ORDER
    assert all(p["description"] for p in swe2["integration"]["principles"])

    assert swe2["doc_meta"] == {"version": "V2.0", "company": "中科创达软件股份有限公司", "modifier": "alice"}


def test_migrate_keeps_existing_swe2_presets():
    project = _project()
    swe2 = project["aspice"]["swe2"]
    swe2["overview"] = {"purpose": "自定义目的", "scope": "自定义范围", "terms": [], "ref_docs": [],
                        "assumptions": [], "project_assumptions": []}
    swe2["software_design"] = {"intro": "自定义简介", "module_diagram_plantuml": "@startuml\n@enduml"}
    swe2["resources"] = {"memory_summary": "峰值 120 MB", "cpu_summary": ""}
    swe2["alternative_arch"] = "自定义备选架构"
    swe2["integration"] = {"order": "自定义顺序", "principles": [
        {"key": "usability", "description": "自定义易用性"}]}
    swe2["doc_meta"] = {"version": "V9.9", "company": "自定义公司", "modifier": "bob"}

    creator_store._migrate_project_inplace(project)

    assert swe2["overview"]["purpose"] == "自定义目的"
    assert swe2["overview"]["scope"] == "自定义范围"
    assert swe2["software_design"]["intro"] == "自定义简介"
    assert swe2["software_design"]["module_diagram_plantuml"] == "@startuml\n@enduml"
    assert swe2["resources"]["memory_summary"] == "峰值 120 MB"
    # 空串仍需补预设
    assert swe2["resources"]["cpu_summary"] == arch_sections.DEFAULT_RESOURCES_CPU_SUMMARY
    assert swe2["alternative_arch"] == "自定义备选架构"
    assert swe2["integration"]["order"] == "自定义顺序"
    assert swe2["integration"]["principles"][0]["description"] == "自定义易用性"
    assert swe2["doc_meta"]["version"] == "V9.9"


def test_default_aspice_carries_swe2_presets():
    aspice = creator_store._default_aspice()
    swe2 = aspice["swe2"]
    assert swe2["software_design"]["intro"] == arch_sections.DEFAULT_SOFTWARE_DESIGN_INTRO
    assert swe2["software_design"]["module_diagram_plantuml"] == ""
    assert swe2["resources"]["memory_summary"] == arch_sections.DEFAULT_RESOURCES_MEMORY_SUMMARY
    assert swe2["alternative_arch"] == arch_sections.DEFAULT_ALTERNATIVE_ARCH
    assert swe2["doc_meta"]["version"] == "V1.0"
