"""P4 后端支撑：GET /api/projects/summary 统一项目汇总列表。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store, project_schema as ps

SESSION_HEADER = {"X-Session-ID": "e" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _make_project(scope=None):
    p = creator_store.create_project("汇总项目", project_type="unified",
                                     project_code="SUM", platform="demo", scope=scope)
    pid = p["project_id"]
    proj = creator_store.get_project(pid)
    proj["aspice"]["swe1"]["requirements"] = [{
        "req_id": "SUM_001-R001", "or_id": "SUM_001", "content": "需求内容",
        "sw_req_desc": "需求描述",
    }]
    creator_store.save_project(proj)
    creator_store.save_test_cases(pid, [{"case_key": "FUNC_001", "case_id": "FUNC_001"}], version="v1")
    return pid


def test_projects_summary(client):
    pid = _make_project()
    # 旧接口也能用
    assert client.get("/api/projects").status_code == 200

    r = client.get("/api/projects/summary")
    assert r.status_code == 200
    items = r.json()["projects"]
    one = next(p for p in items if p["project_id"] == pid)
    assert one["name"] == "汇总项目"
    assert one["project_code"] == "SUM"
    assert one["platform"] == "demo"
    assert set(one["stages"]) == set(ps.STAGES)
    assert one["stages"]["swe1"]["status"] == "ready"
    assert one["stages"]["swe6"]["status"] == "ready"
    assert one["overall"]["completed"] == ["swe1", "swe6"]
    assert "coverage" in one
    assert one["coverage"]["sw_cases_total"] >= 1
    assert "last_run_at" in one


def test_projects_summary_last_run(client, monkeypatch):
    pid = _make_project()

    class FakeHistory:
        def list_runs(self, limit=50, offset=0, project_id="", case_version=""):
            if project_id != pid:
                return [], 0
            return [{"run_id": "r_1", "started_at": "2026-12-17 10:00:00"}], 1

    monkeypatch.setattr("app.core.history_store.get_history_store", lambda: FakeHistory())
    items = client.get("/api/projects/summary").json()["projects"]
    one = next(p for p in items if p["project_id"] == pid)
    assert one["last_run_at"] == "2026-12-17 10:00:00"
    assert one["last_run_id"] == "r_1"


def test_projects_summary_empty(client):
    r = client.get("/api/projects/summary")
    assert r.status_code == 200
    assert r.json()["projects"] == []
