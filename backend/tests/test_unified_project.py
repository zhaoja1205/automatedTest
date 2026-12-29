"""P1 统一项目实体：project_type="unified" 创建、读时补齐统一字段、list_all_projects、能力判定守卫。"""
from __future__ import annotations

import json
import os

import pytest

from app.core import creator_store, project_schema


def test_create_unified_project_defaults(tmp_base=None):
    p = creator_store.create_project("统一项目", project_type="unified",
                                     project_code="PREDEV", platform="hirain_bowneo",
                                     trace_policy="strict")
    assert p["project_type"] == "unified"
    assert p["project_code"] == "PREDEV"
    assert p["aspice"]["project_code"] == "PREDEV"
    assert p["platform"] == "hirain_bowneo"
    assert p["trace_policy"] == "strict"
    assert set(p["scope"]) == set(project_schema.STAGES)
    assert all(v["enabled"] for v in p["scope"].values())
    assert p["unit"] == {"enabled": False, "test_root": ""}
    assert p["integration"] == {"enabled": False, "test_root": ""}
    assert p["id_aliases"] == []
    assert isinstance(p.get("test"), dict)

    pid = p["project_id"]
    assert os.path.isdir(creator_store.test_cases_dir(pid))
    fresh = creator_store.get_project(pid)
    assert fresh["project_type"] == "unified"
    assert fresh["scope"]["swe6"]["enabled"] is True


def test_create_unified_project_custom_scope():
    p = creator_store.create_project(
        "只做详设和软测", project_type="unified",
        scope={"swe3": {"enabled": True, "entry": "standalone"},
               "swe6": {"enabled": True}})
    assert p["scope"]["swe3"] == {"enabled": True, "entry": "standalone"}
    assert p["scope"]["swe3"]["enabled"] is True
    assert p["scope"]["swe6"]["enabled"] is True
    # 契约：新项目未显式声明的阶段默认 enabled=true（要禁用需显式 enabled=false）
    assert p["scope"]["swe1"]["enabled"] is True


def test_create_unified_project_explicit_disable():
    p = creator_store.create_project(
        "只做详设和软测", project_type="unified",
        scope={"swe1": {"enabled": False}, "swe2": {"enabled": False},
               "swe3": {"enabled": True, "entry": "standalone"},
               "swe4": {"enabled": False}, "swe5": {"enabled": False},
               "swe6": {"enabled": True}})
    assert p["scope"]["swe1"]["enabled"] is False
    assert p["scope"]["swe2"]["enabled"] is False
    assert p["scope"]["swe3"] == {"enabled": True, "entry": "standalone"}
    assert p["scope"]["swe6"]["enabled"] is True


def test_legacy_project_read_adds_unified_fields_without_writing():
    pid = "legacy123456"
    os.makedirs(os.path.join(creator_store.BASE_DIR, pid), exist_ok=True)
    pf = os.path.join(creator_store.BASE_DIR, pid, "project.json")
    raw = {"project_id": pid, "project_type": "aspice", "name": "旧 ASPICE",
           "aspice": {"project_code": "OLD",
                      "swe1": {"requirements": [{"req_id": "OLD_001-R001"}]}}}
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(raw, f)

    got = creator_store.get_project(pid)
    assert got["scope"]["swe1"]["enabled"] is True
    assert got["scope"]["swe2"]["enabled"] is True
    assert got["scope"]["swe3"]["enabled"] is True
    # 旧项目没有 scope 时默认六阶段全开（含 SWE.4 单元 / SWE.5 集成 / SWE.6 软测）
    assert got["scope"]["swe4"]["enabled"] is True
    assert got["scope"]["swe5"]["enabled"] is True
    assert got["scope"]["swe6"]["enabled"] is True
    assert got["trace_policy"] == "loose"
    assert got["unit"] == {"enabled": False, "test_root": ""}
    assert got["integration"] == {"enabled": False, "test_root": ""}
    assert got["id_aliases"] == []
    # 读时迁移不落盘
    with open(pf, encoding="utf-8") as f:
        assert json.load(f) == raw


def test_list_all_projects_includes_all_types_and_infers_scope():
    creator_store.create_project("A", project_type="aspice")
    creator_store.create_project("T", project_type="test")
    creator_store.create_project("U", project_type="unified")
    creator_store.create_project("C", project_type="creator")

    items = {p["name"]: p for p in creator_store.list_all_projects()}
    assert set(items) == {"A", "T", "U", "C"}
    # 没有显式 scope 的旧项目默认六阶段全开
    assert [s for s, v in items["A"]["scope"].items() if v["enabled"]] == list(project_schema.STAGES)
    assert [s for s, v in items["T"]["scope"].items() if v["enabled"]] == list(project_schema.STAGES)
    assert [s for s, v in items["U"]["scope"].items() if v["enabled"]] == list(project_schema.STAGES)
    assert "test" in items["U"]["capabilities"]
    assert "aspice" in items["U"]["capabilities"]


def test_old_list_projects_filter_semantics_unchanged():
    """旧接口过滤语义在 P1 保持不变。"""
    creator_store.create_project("A", project_type="aspice")
    creator_store.create_project("T", project_type="test")
    creator_store.create_project("C", project_type="creator")
    assert [p["name"] for p in creator_store.list_projects(project_type="test")] == ["T"]
    assert [p["name"] for p in creator_store.list_projects(project_type="aspice")] == ["A"]
    assert [p["name"] for p in creator_store.list_projects(project_type="creator")] == ["C"]


def test_unified_project_accepts_test_operations():
    """能力判定取代类型判定：unified 项目可存用例版本、设 profile。"""
    p = creator_store.create_project("U", project_type="unified")
    pid = p["project_id"]
    creator_store.save_test_cases(pid, [{"case_id": "C001", "description": "x"}], version="v1")
    assert creator_store.load_test_cases(pid, "v1")[0]["case_id"] == "C001"
    creator_store.set_project_profile(pid, "projects/chery.yaml", "boards/bowneo.yaml")
    got = creator_store.get_project(pid)
    assert got["test"]["profile"] == "projects/chery.yaml"
    assert got["test"]["active_case_version"] == "v1"


def test_non_test_project_still_rejected_for_test_operations():
    """scope 未启用 SWE.6 且无 test 块的项目，仍然拒绝测试操作。"""
    p = creator_store.create_project("A", project_type="aspice")
    pid = p["project_id"]
    project = creator_store.get_project(pid)
    scope = project_schema.normalize_scope(
        {"swe1": {"enabled": True}, "swe6": {"enabled": False}}, legacy_infer=True)
    project["scope"] = scope
    creator_store.save_project(project)
    with pytest.raises(ValueError):
        creator_store.save_test_cases(pid, [], version="v1")


def test_legacy_aspice_project_with_swe6_enabled_accepts_test_operations():
    """旧 aspice 项目（无 test 块）默认六阶段全开：SWE.6 上传用例不应报「不是测试类型」。"""
    p = creator_store.create_project("A2", project_type="aspice")
    pid = p["project_id"]
    assert "test" in project_schema.project_capabilities(creator_store.get_project(pid))
    info = creator_store.save_test_cases(pid, [{"case_id": "C001"}], version="v1")
    assert info["version"] == "v1"
    got = creator_store.get_project(pid)
    assert got["test"]["active_case_version"] == "v1"


def test_save_project_is_atomic_and_lockable():
    p = creator_store.create_project("U", project_type="unified")
    pid = p["project_id"]
    p["name"] = "改名"
    creator_store.save_project(p)
    pf = os.path.join(creator_store.project_dir(pid), "project.json")
    assert os.path.isfile(pf)
    # 项目改名后目录名跟随项目名
    assert os.path.basename(creator_store.project_dir(pid)) == "改名"
    # 临时文件不残留
    assert not [n for n in os.listdir(os.path.dirname(pf)) if n.endswith(".tmp")]
