"""P0 数据契约：project_schema 的默认值、归一化与校验。"""
from __future__ import annotations

from app.core import project_schema as ps


# ---- scope ----

def test_default_scope_enables_all_six_stages():
    scope = ps.default_scope()
    assert set(scope.keys()) == set(ps.STAGES)
    for stage in ps.STAGES:
        assert scope[stage]["enabled"] is True
        assert scope[stage]["entry"] == "project"
    assert ps.validate_scope(scope) == []


def test_default_unit_and_integration():
    assert ps.default_unit() == {"enabled": False, "test_root": ""}
    assert ps.default_integration() == {"enabled": False, "test_root": ""}


def test_normalize_scope_legacy_missing_stage_is_disabled():
    scope = ps.normalize_scope({"swe1": {"enabled": True}}, legacy_infer=True)
    assert scope["swe1"]["enabled"] is True
    assert scope["swe2"]["enabled"] is False
    assert scope["swe6"]["enabled"] is False
    assert all(scope[s]["entry"] == "project" for s in ps.STAGES)


def test_normalize_scope_new_missing_stage_is_enabled():
    scope = ps.normalize_scope({"swe1": {"enabled": False}})
    assert scope["swe1"]["enabled"] is False
    assert scope["swe2"]["enabled"] is True
    assert scope["swe6"]["enabled"] is True


def test_normalize_scope_none_input():
    assert ps.validate_scope(ps.normalize_scope(None, legacy_infer=True)) == []
    assert all(not s["enabled"] for s in ps.normalize_scope(None, legacy_infer=True).values())
    assert all(s["enabled"] for s in ps.normalize_scope(None).values())


def test_normalize_scope_entry_and_roundtrip():
    raw = {"swe3": {"enabled": True, "entry": "standalone"},
           "swe6": {"enabled": True, "entry": "bogus"}}
    scope = ps.normalize_scope(raw)
    assert scope["swe3"]["entry"] == "standalone"
    assert scope["swe6"]["entry"] == "project"  # 非法 entry 回退默认
    assert ps.normalize_scope(scope) == scope


def test_validate_scope_rejects_bad_input():
    assert ps.validate_scope("x")
    assert ps.validate_scope({"swe9": {"enabled": True}})
    assert ps.validate_scope({"swe1": {"enabled": "yes"}})
    assert ps.validate_scope({"swe1": {"enabled": True, "entry": "nope"}})
    assert ps.validate_scope({"swe1": "yes"})


# ---- trace_policy ----

def test_normalize_trace_policy():
    assert ps.normalize_trace_policy(None) == "loose"
    assert ps.normalize_trace_policy("strict") == "strict"
    assert ps.normalize_trace_policy("STRICT") == "loose"
    assert ps.normalize_trace_policy("weird") == "loose"
    assert ps.validate_trace_policy("loose") == []
    assert ps.validate_trace_policy("strict") == []
    assert ps.validate_trace_policy("weird")


# ---- unit / integration ----

def test_validate_unit_binding():
    assert ps.validate_binding({"enabled": False, "test_root": ""}) == []
    assert ps.validate_binding({"enabled": True, "test_root": "/tmp/u"}) == []
    # enabled 但没有目录 → 不合法
    assert ps.validate_binding({"enabled": True, "test_root": ""})
    assert ps.validate_binding({"enabled": "yes", "test_root": ""})
    assert ps.validate_binding(None)


# ---- id_aliases ----

def test_normalize_and_validate_id_aliases():
    raw = [{"alias": "PREDEV-T001", "id": "PREDEV_001-R001-T001"}]
    assert ps.normalize_id_aliases(raw) == raw
    assert ps.validate_id_aliases(raw) == []
    # 重复 alias
    dup = raw + [{"alias": "PREDEV-T001", "id": "X"}]
    assert ps.validate_id_aliases(dup)
    # 缺字段
    assert ps.validate_id_aliases([{"alias": "A"}])
    assert ps.validate_id_aliases("nope")
    assert ps.normalize_id_aliases(None) == []


# ---- links ----

def _link(**kw):
    base = {
        "id": "l_1a2b3c4d",
        "from_type": "swe6_case",
        "from_id": "FUNC_001",
        "case_version": "v3",
        "to_type": "swe1_req",
        "to_id": "PREDEV_001-R001",
        "relation": "tests",
        "source": "manual",
        "created_at": "2026-12-17 10:00:00",
    }
    base.update(kw)
    return base


def test_validate_link_ok():
    assert ps.validate_link(_link()) == []
    # 非用例节点可以不带 case_version
    assert ps.validate_link(_link(from_type="swe1_req", from_id="PREDEV_001-R001",
                                  to_type="swe2_arch", to_id="PREDEV_001-R001-A001",
                                  case_version="")) == []


def test_validate_link_requires_case_version_for_case_nodes():
    assert ps.validate_link(_link(case_version=""))
    assert ps.validate_link(_link(case_version=None))
    assert ps.validate_link(_link(from_type="swe4_case", from_id="D001-F01.01", case_version=""))
    assert ps.validate_link(_link(from_type="swe5_case", from_id="A001-I001", case_version=""))


def test_validate_link_rejects_bad_enums_and_ids():
    assert ps.validate_link(_link(from_type="unknown"))
    assert ps.validate_link(_link(to_type="unknown"))
    assert ps.validate_link(_link(relation="covers"))
    assert ps.validate_link(_link(source="guess"))
    assert ps.validate_link(_link(id="bad"))
    assert ps.validate_link(_link(from_id=""))
    assert ps.validate_link(_link(to_id=""))
    assert ps.validate_link(_link(from_type="swe1_req", from_id="X",
                                  to_type="swe1_req", to_id="X", case_version=""))
    assert ps.validate_link(None)


# ---- capabilities ----

def test_project_capabilities():
    assert ps.project_capabilities({"project_type": "test", "test": {}}) == {"test"}
    assert ps.project_capabilities({"project_type": "aspice", "aspice": {}}) == {"aspice"}
    unified = {"project_type": "unified", "aspice": {}, "test": {},
               "unit": {"enabled": True, "test_root": "/u"},
               "integration": {"enabled": False, "test_root": ""}}
    assert ps.project_capabilities(unified) == {"aspice", "test", "unit", "integration"}
    # 无 project_type 的旧项目：按内容
    assert ps.project_capabilities({"test": {}}) == {"test"}
    assert ps.project_capabilities({"aspice": {"project_code": "X"}}) == {"aspice"}
    assert ps.project_capabilities({}) == set()


def test_project_capabilities_scope_swe6_enables_test():
    """无 test 块但 scope 启用 SWE.6 的旧项目，具备 test 能力。"""
    scope_on = {"swe6": {"enabled": True}}
    assert "test" in ps.project_capabilities(
        {"project_type": "aspice", "aspice": {}, "scope": scope_on})
    scope_off = {"swe6": {"enabled": False}}
    assert "test" not in ps.project_capabilities(
        {"project_type": "aspice", "aspice": {}, "scope": scope_off})


def test_default_project_fields_helper():
    fields = ps.default_unified_fields()
    assert fields["trace_policy"] == "loose"
    assert set(fields["scope"].keys()) == set(ps.STAGES)
    assert fields["id_aliases"] == []
    assert fields["unit"] == ps.default_unit()
    assert fields["integration"] == ps.default_integration()
