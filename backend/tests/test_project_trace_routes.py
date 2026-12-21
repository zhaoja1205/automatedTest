"""P3 关联与追溯路由：/projects/{id}/links*、/trace/summary、/trace/coverage。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store

SESSION_HEADER = {"X-Session-ID": "9" * 32}
D001 = "PRE_001-R001-A001-D001"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr("app.core.history_store.get_history_store",
                        lambda: _EmptyHistory())
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


class _EmptyHistory:
    def list_runs(self, limit=1, offset=0, project_id="", case_version=""):
        return ([], 0)

    def get_run_results(self, run_id):
        return []


def _project(tmp_path):
    p = creator_store.create_project("追溯路由", project_type="unified")
    pid = p["project_id"]
    p["aspice"]["swe1"]["requirements"] = [
        {"or_id": "PRE_001", "req_id": "PRE_001-R001", "content": "YUV",
         "review_status": "accepted"},
        {"or_id": "PRE_001", "req_id": "PRE_001-R002", "content": "RAW",
         "review_status": "accepted"},
    ]
    p["aspice"]["swe2"]["mappings"] = [
        {"swe1_id": "PRE_001-R001", "swe2_id": "PRE_001-R001-A001",
         "component_id": "A001", "component": "Serializer"},
    ]
    p["aspice"]["swe3"] = {
        "composition": {"composition_rows": [
            {"swe1_id": "PRE_001-R001", "swe2_id": "PRE_001-R001-A001",
             "component": "Serializer", "swe3_ids": D001},
        ]},
        "modules": [{"component_id": "A001", "slug": "Serializer",
                     "classes": [{"design_id": D001, "class_name": "Serializer",
                                  "functions": []}]}],
    }
    p["unit"] = {"enabled": True, "test_root": "",
                 "cases": [{"case_id": "U1", "name": "u1", "design_id": D001}]}
    p["integration"] = {"enabled": True, "test_root": "",
                        "cases": [{"case_id": "I1", "name": "i1",
                                   "arch_id": "PRE_001-R001-A001"}]}
    p["id_aliases"] = [{"alias": "PRE_001-T099", "id": "PRE_001-R002"}]
    creator_store.save_project(p)
    creator_store.save_test_cases(pid, [
        {"case_id": "C1", "description": "sw1", "requirement_id": "PRE_001-R001"},
        {"case_id": "C2", "description": "sw2", "requirement_id": "PRE_001-T099"},
        {"case_id": "C3", "description": "sw3", "requirement_id": "UNKNOWN-1"},
    ], version="v1")
    return pid


def test_links_crud(client, tmp_path):
    pid = _project(tmp_path)
    body = {"links": [{
        "from_type": "swe6_case", "from_id": "C1", "case_version": "v1",
        "to_type": "swe1_req", "to_id": "PRE_001-R001", "relation": "tests",
        "source": "manual"}]}
    r = client.post(f"/api/projects/{pid}/links", json=body)
    assert r.status_code == 200
    data = r.json()
    assert len(data["added"]) == 1
    assert data["total"] == 1
    link_id = data["added"][0]["id"]

    r = client.get(f"/api/projects/{pid}/links", params={"from_type": "swe6_case"})
    assert r.status_code == 200
    assert r.json()["total"] == 1
    assert len(r.json()["links"]) == 1

    r = client.get(f"/api/projects/{pid}/links", params={"to_id": "NOPE"})
    assert r.json()["total"] == 0

    # 重复提交幂等
    r = client.post(f"/api/projects/{pid}/links", json=body)
    assert r.json()["added"] == []
    assert len(r.json()["skipped"]) == 1

    r = client.delete(f"/api/projects/{pid}/links/{link_id}")
    assert r.status_code == 200
    assert r.json()["deleted"] is True
    assert client.delete(f"/api/projects/{pid}/links/{link_id}").status_code == 404


def test_links_post_invalid_400(client, tmp_path):
    pid = _project(tmp_path)
    r = client.post(f"/api/projects/{pid}/links", json={"links": [{
        "from_type": "bogus", "from_id": "X", "to_type": "swe1_req",
        "to_id": "PRE_001-R001", "relation": "tests", "source": "manual"}]})
    assert r.status_code == 400
    r2 = client.post(f"/api/projects/{pid}/links", json={"links": "no"})
    assert r2.status_code == 400


def test_links_auto(client, tmp_path):
    pid = _project(tmp_path)
    r = client.post(f"/api/projects/{pid}/links/auto", json={})
    assert r.status_code == 200
    body = r.json()
    # U1 -> D001, I1 -> arch, C1 -> R001, C2 (alias) -> R002
    assert body["added"] == 4
    assert body["matched"]["unit"] == 1
    assert body["matched"]["integration"] == 1
    assert body["matched"]["sw"] == 2
    assert body["unmatched"]["sw"] == ["C3"]

    links = client.get(f"/api/projects/{pid}/links").json()["links"]
    assert all(l["source"] == "auto" for l in links)
    targets = {(l["from_type"], l["from_id"]): l["to_id"] for l in links}
    assert targets[("swe4_case", "U1")] == D001
    assert targets[("swe5_case", "I1")] == "PRE_001-R001-A001"
    assert targets[("swe6_case", "C1")] == "PRE_001-R001"
    assert targets[("swe6_case", "C2")] == "PRE_001-R002"

    # 幂等：再次 auto 不重复新增
    r2 = client.post(f"/api/projects/{pid}/links/auto", json={})
    assert r2.json()["added"] == 0


def test_trace_summary_and_coverage(client, tmp_path):
    pid = _project(tmp_path)
    client.post(f"/api/projects/{pid}/links/auto", json={})
    r = client.get(f"/api/projects/{pid}/trace/summary")
    assert r.status_code == 200
    summary = r.json()
    assert summary["stages"]["swe1"]["requirements"] == 2
    assert summary["stages"]["swe3"]["details"] == 1
    assert summary["stages"]["swe6"]["cases"] == 3
    assert summary["coverage"]["requirements_with_sw_test"] == 2
    assert "unlinked" in summary
    assert "C3" in summary["unlinked"]["cases"]

    r = client.get(f"/api/projects/{pid}/trace/coverage")
    assert r.status_code == 200
    cov = r.json()
    assert cov["requirements_total"] == 2
    assert cov["requirements_with_sw_test"] == 2
    assert "sw_cases_total" in cov


def test_trace_routes_404(client):
    assert client.get("/api/projects/nope/links").status_code == 404
    assert client.post("/api/projects/nope/links/auto", json={}).status_code == 404
    assert client.get("/api/projects/nope/trace/summary").status_code == 404


def test_aspice_trace_model_includes_links_and_new_fields(client, tmp_path):
    pid = _project(tmp_path)
    client.post(f"/api/projects/{pid}/links/auto", json={})
    r = client.get(f"/api/aspice/projects/{pid}/trace/model")
    assert r.status_code == 200
    model = r.json()
    assert [c["id"] for c in model["sw_cases"]] == ["C1", "C2", "C3"]
    assert len(model["unit_cases"]) == 1
    r = client.get(f"/api/aspice/projects/{pid}/trace/matrix")
    assert r.status_code == 200
    matrix = r.json()["matrix"]
    assert "swe6" in [c["id"] for c in matrix["columns"]]
    r = client.get(f"/api/aspice/projects/{pid}/trace/puml", params={"level": "sw"})
    assert r.status_code == 200
    assert "C1" in r.json()["puml"]
