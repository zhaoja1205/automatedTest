"""P3 六层追溯模型：SWE.4/5/6 测试层、未关联分组、覆盖率、scope 门禁与输出扩展。"""
from __future__ import annotations

import pytest

from app.core import creator_store, project_schema as ps, trace_uml

REQS = [
    {"or_id": "PRE_001", "req_id": "PRE_001-R001", "content": "支持 YUV 输出",
     "sw_req_desc": "YUV 输出", "software_mark": "Original", "review_status": "accepted"},
    {"or_id": "PRE_001", "req_id": "PRE_001-R002", "content": "支持 RAW 输出",
     "sw_req_desc": "RAW 输出", "software_mark": "Original", "review_status": "accepted"},
]
MAPS = [
    {"swe1_id": "PRE_001-R001", "swe2_id": "PRE_001-R001-A001",
     "component_id": "A001", "component": "Serializer"},
    {"swe1_id": "PRE_001-R002", "swe2_id": "PRE_001-R002-A001",
     "component_id": "A001", "component": "Serializer"},
]
D001 = "PRE_001-R001-A001-D001"
SWE3 = {
    "composition": {"composition_rows": [
        {"swe1_id": "PRE_001-R001", "swe2_id": "PRE_001-R001-A001",
         "component": "Serializer", "swe3_ids": D001},
    ]},
    "modules": [{"component_id": "A001", "slug": "Serializer",
                 "classes": [{"design_id": D001, "class_name": "Serializer",
                              "functions": [{"design_id": D001 + "-F01", "name": "Configure"}]}]}],
}


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    yield tmp_path


def _make(base, *, scope=None, cases=None, trace_policy="loose"):
    p = creator_store.create_project("追溯", project_type="unified", scope=scope,
                                     trace_policy=trace_policy)
    pid = p["project_id"]
    p["aspice"]["swe1"]["requirements"] = [dict(r) for r in REQS]
    p["aspice"]["swe2"]["mappings"] = [dict(m) for m in MAPS]
    p["aspice"]["swe3"] = {k: v for k, v in SWE3.items()}
    p["unit"] = {"enabled": True, "test_root": "",
                 "cases": [{"case_id": "U1", "name": "u1", "design_id": D001}]}
    p["integration"] = {"enabled": True, "test_root": "",
                        "cases": [{"case_id": "I1", "name": "i1",
                                   "arch_id": "PRE_001-R001-A001"}]}
    creator_store.save_project(p)
    if cases is not None:
        creator_store.save_test_cases(pid, cases, version="v1")
    return pid


LINKS = [
    {"id": "l_00000001", "from_type": "swe6_case", "from_id": "C1", "case_version": "v1",
     "to_type": "swe1_req", "to_id": "PRE_001-R001", "relation": "tests",
     "source": "manual"},
    {"id": "l_00000002", "from_type": "swe4_case", "from_id": "U1", "case_version": "v1",
     "to_type": "swe3_detail", "to_id": D001, "relation": "tests", "source": "auto"},
    {"id": "l_00000003", "from_type": "swe5_case", "from_id": "I1", "case_version": "v1",
     "to_type": "swe2_arch", "to_id": "PRE_001-R001-A001", "relation": "tests",
     "source": "auto"},
]


def test_model_has_six_level_fields_and_legacy_fields(base):
    pid = _make(base, cases=[{"case_id": "C1", "description": "sw1"}])
    project = creator_store.get_project(pid)
    model = trace_uml.build_trace_model(project, links=LINKS)
    for key in ("requirements", "arch", "details", "or_nodes", "coverage"):
        assert key in model
    assert [c["id"] for c in model["unit_cases"]] == ["U1"]
    assert [c["id"] for c in model["integration_cases"]] == ["I1"]
    assert [c["id"] for c in model["sw_cases"]] == ["C1"]
    assert model["sw_cases"][0]["case_version"] == "v1"
    assert model["sw_cases"][0]["last_status"] == "NT"
    assert model["unit_cases"][0]["design_id"] == D001
    assert model["unit_cases"][0]["linked_to"] == [D001]


def test_coverage_and_unlinked(base):
    pid = _make(base, cases=[{"case_id": "C1", "description": "sw1"},
                             {"case_id": "C2", "description": "sw2"}])
    project = creator_store.get_project(pid)
    model = trace_uml.build_trace_model(project, links=LINKS)
    cov = model["coverage"]
    assert cov["requirements_with_sw_test"] == 1
    assert cov["details_with_unit_test"] == 1
    assert cov["arch_with_integration_test"] == 1
    assert cov["sw_cases_total"] == 2
    assert cov["sw_cases_linked"] == 1
    assert cov["sw_cases_unlinked"] == 1
    assert "requirements_sw_test_pass_rate" in cov
    unlinked = model["unlinked"]
    assert "PRE_001-R002" in unlinked["requirements"]
    assert "PRE_001-R001" not in unlinked["requirements"]
    assert unlinked["details"] == []
    assert len(unlinked["cases"]) == 1


def test_matrix_columns_include_test_layers(base):
    pid = _make(base, cases=[{"case_id": "C1", "description": "sw1"}])
    project = creator_store.get_project(pid)
    model = trace_uml.build_trace_model(project, links=LINKS)
    matrix = trace_uml.build_coverage_matrix(model)
    col_ids = [c["id"] for c in matrix["columns"]]
    for cid in ("swe3_detail", "swe4", "swe5", "swe6"):
        assert cid in col_ids
    assert "A001" in col_ids
    row = next(r for r in matrix["rows"] if r["req_id"] == "PRE_001-R001")
    assert row["cells"]["swe6"] == 1
    assert row["cells"]["swe4"] == 1
    assert row["cells"]["swe5"] == 1
    row2 = next(r for r in matrix["rows"] if r["req_id"] == "PRE_001-R002")
    assert row2["cells"].get("swe6", 0) == 0
    svg = trace_uml.render_coverage_svg(matrix)
    assert "SWE.6" in svg or "swe6" in svg


def test_mindmap_new_levels_and_sankey_cases(base):
    pid = _make(base, cases=[{"case_id": "C1", "description": "sw1"}])
    project = creator_store.get_project(pid)
    model = trace_uml.build_trace_model(project, links=LINKS)
    assert "U1" in trace_uml.to_mindmap(model, level="unit")
    assert "I1" in trace_uml.to_mindmap(model, level="integration")
    assert "C1" in trace_uml.to_mindmap(model, level="sw")
    assert "C1" in trace_uml.to_mindmap(model, level="detail")
    svg = trace_uml.to_sankey_static(model)
    assert "C1" in svg
    assert "SWE.6" in svg or "测试用例" in svg


def test_check_ready_scope_only_enabled(base):
    scope = {s: {"enabled": s == "swe6"} for s in ps.STAGES}
    pid = _make(base, scope=scope)
    project = creator_store.get_project(pid)
    gate = trace_uml.check_ready(project)
    assert gate["ready"] is True
    assert gate["missing"] == []

    scope2 = {s: {"enabled": s in ("swe1", "swe2", "swe3")} for s in ps.STAGES}
    pid2 = _make(base, scope=scope2)
    p2 = creator_store.get_project(pid2)
    p2["aspice"]["swe3"] = {}
    gate2 = trace_uml.check_ready(p2)
    assert gate2["ready"] is False
    assert gate2["missing"] == ["swe3"]


def test_check_ready_legacy_without_scope_keeps_old_rules(base):
    legacy = {"aspice": {"swe1": {"requirements": REQS},
                         "swe2": {"mappings": MAPS}, "swe3": {}}}
    gate = trace_uml.check_ready(legacy)
    assert gate["ready"] is False
    assert "swe3" in gate["missing"]
    assert gate["warnings"] == []
    assert gate["gate_messages"] == []


def test_check_ready_loose_vs_strict(base):
    scope = {s: {"enabled": s in ("swe1", "swe2", "swe3")} for s in ps.STAGES}
    pid = _make(base, scope=scope, trace_policy="loose")
    p = creator_store.get_project(pid)
    p["aspice"]["swe3"] = {}
    creator_store.save_project(p)
    g_l = trace_uml.check_ready(creator_store.get_project(pid))
    assert g_l["ready"] is False
    assert g_l["warnings"]
    assert g_l["gate_messages"] == []

    p = creator_store.get_project(pid)
    p["trace_policy"] = "strict"
    creator_store.save_project(p)
    g_s = trace_uml.check_ready(creator_store.get_project(pid))
    assert g_s["warnings"] == []
    assert g_s["gate_messages"]


def test_last_status_from_history(base, monkeypatch):
    pid = _make(base, cases=[{"case_id": "C1", "description": "sw1"},
                             {"case_id": "C2", "description": "sw2"}])

    class FakeHistory:
        def list_runs(self, limit=1, offset=0, project_id="", case_version=""):
            return ([{"run_id": "r1", "case_version": "v1",
                      "started_at": "2026-12-17 10:00:00"}], 1)

        def get_run_results(self, run_id):
            return [{"case_id": "C1", "status": "PASS"}]

    monkeypatch.setattr("app.core.history_store.get_history_store",
                        lambda: FakeHistory())
    project = creator_store.get_project(pid)
    model = trace_uml.build_trace_model(project, links=LINKS)
    by_id = {c["id"]: c for c in model["sw_cases"]}
    assert by_id["C1"]["last_status"] == "PASS"
    assert by_id["C2"]["last_status"] == "NT"
    assert model["coverage"]["requirements_sw_test_pass_rate"] == 100.0
