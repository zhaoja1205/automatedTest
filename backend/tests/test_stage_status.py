"""P2 stage_status：六阶段自身状态、上游 warnings / gate_messages、disabled 处理。"""
from __future__ import annotations

import os

import pytest

from app.core import creator_store, project_schema as ps, stage_status


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    yield tmp_path


def _unified(scope=None):
    p = creator_store.create_project("阶段测试", project_type="unified", scope=scope)
    return p


def test_all_disabled_stages_fixed_and_excluded_from_overall(base):
    p = _unified({s: {"enabled": False} for s in ps.STAGES})
    res = stage_status.compute_stage_status(p)
    for s in ps.STAGES:
        assert res["stages"][s]["status"] == "disabled"
        assert res["stages"][s]["enabled"] is False
        assert res["stages"][s]["warnings"] == []
    assert res["overall"]["enabled"] == []
    assert res["overall"]["completed"] == []
    assert res["overall"]["missing"] == []
    assert res["trace_policy"] == "loose"


def test_empty_project_stages_are_empty(base):
    p = _unified()
    res = stage_status.compute_stage_status(p)
    for s in ("swe1", "swe2", "swe3", "swe4", "swe5", "swe6"):
        assert res["stages"][s]["status"] == "empty"
    assert res["overall"]["completed"] == []
    assert res["overall"]["missing"] == list(ps.STAGES)


def test_swe1_ready_and_partial(base):
    p = _unified()
    pid = p["project_id"]
    p["aspice"]["swe1"]["requirements"] = [{"req_id": "", "or_id": "", "content": "无ID行"}]
    creator_store.save_project(p)
    got = creator_store.get_project(pid)
    res = stage_status.compute_stage_status(got)
    assert res["stages"]["swe1"]["status"] == "partial"
    assert res["stages"]["swe1"]["stats"]["requirements_total"] == 1

    p = creator_store.get_project(pid)
    p["aspice"]["swe1"]["requirements"] = [
        {"req_id": "PREDEV_001-R001", "or_id": "PREDEV_001", "content": "有ID"}]
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe1"]["status"] == "ready"
    assert res["stages"]["swe1"]["stats"]["requirements_traceable"] == 1
    assert "swe1" in res["overall"]["completed"]


def test_swe2_swe3_ready_from_data(base):
    p = _unified()
    pid = p["project_id"]
    p["aspice"]["swe1"]["requirements"] = [
        {"req_id": "PREDEV_001-R001", "or_id": "PREDEV_001", "content": "需求"}]
    p["aspice"]["swe2"]["mappings"] = [
        {"swe1_id": "PREDEV_001-R001", "component_id": "A001", "swe2_id": "PREDEV_001-R001-A001"}]
    p["aspice"]["swe3"]["modules"] = [
        {"component_id": "A001", "design_id": "PREDEV_001-R001-A001-D001",
         "functions": [{"design_id": "PREDEV_001-R001-A001-D001", "name": "f"}]}]
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe2"]["status"] == "ready"
    assert res["stages"]["swe3"]["status"] == "ready"
    assert res["stages"]["swe2"]["stats"]["mappings_valid"] >= 1


def test_unit_binding_status(base, tmp_path):
    p = _unified()
    pid = p["project_id"]
    p["unit"] = {"enabled": True, "test_root": str(tmp_path / "missing")}
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe4"]["status"] == "blocked"
    assert any("不存在" in w for w in res["stages"]["swe4"]["warnings"])

    d = tmp_path / "unit_tests"
    d.mkdir()
    p = creator_store.get_project(pid)
    p["unit"] = {"enabled": True, "test_root": str(d)}
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe4"]["status"] == "ready"


def test_swe6_status_and_linked_count(base):
    p = _unified()
    pid = p["project_id"]
    creator_store.save_test_cases(pid, [
        {"case_id": "C001", "description": "a"}, {"case_id": "C002", "description": "b"}], version="v1")
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe6"]["status"] == "ready"
    assert res["stages"]["swe6"]["stats"]["cases_total"] == 2
    assert res["stages"]["swe6"]["stats"]["cases_linked"] == 0

    links = [{"from_type": "swe6_case", "from_id": "C001", "case_version": "v1",
              "to_type": "swe1_req", "to_id": "PREDEV_001-R001",
              "relation": "tests", "source": "manual"}]
    res = stage_status.compute_stage_status(creator_store.get_project(pid), links=links)
    assert res["stages"]["swe6"]["stats"]["cases_linked"] == 1


def test_loose_vs_strict_upstream_messages(base):
    p = _unified()
    pid = p["project_id"]
    # 只做 swe2：上游 swe1 为空
    p["scope"] = ps.normalize_scope(
        {"swe1": {"enabled": True}, "swe2": {"enabled": True},
         "swe3": {"enabled": False}, "swe4": {"enabled": False},
         "swe5": {"enabled": False}, "swe6": {"enabled": False}}, legacy_infer=True)
    p["trace_policy"] = "loose"
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe2"]["status"] == "empty"
    assert any("SWE1" in w.upper() for w in res["stages"]["swe2"]["warnings"])
    assert res["stages"]["swe2"]["gate_messages"] == []

    p = creator_store.get_project(pid)
    p["trace_policy"] = "strict"
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe2"]["warnings"] == []
    assert any("SWE1" in m.upper() for m in res["stages"]["swe2"]["gate_messages"])


def test_disabled_upstream_does_not_warn(base):
    p = _unified()
    pid = p["project_id"]
    p["scope"] = ps.normalize_scope(
        {"swe2": {"enabled": True}}, legacy_infer=True)
    creator_store.save_project(p)
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe2"]["status"] == "empty"
    assert res["stages"]["swe2"]["warnings"] == []


def test_standalone_stage_does_not_depend_on_upstream(base):
    """SWE.6 只做自身时不受上游状态影响：status=ready，仅 warning。"""
    p = _unified()
    pid = p["project_id"]
    p["scope"] = ps.normalize_scope(
        {"swe1": {"enabled": False}, "swe6": {"enabled": True}}, legacy_infer=True)
    creator_store.save_project(p)
    creator_store.save_test_cases(pid, [{"case_id": "C1", "description": "x"}], version="v1")
    res = stage_status.compute_stage_status(creator_store.get_project(pid))
    assert res["stages"]["swe6"]["status"] == "ready"
    assert res["stages"]["swe6"]["warnings"] == []
    assert "swe6" in res["overall"]["completed"]
