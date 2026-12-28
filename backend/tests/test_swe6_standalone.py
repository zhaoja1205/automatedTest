"""P2 SWE.6 独立执行：只启用 SWE.6 的项目跑用例/判据/阶段状态不依赖 aspice 数据。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store, project_schema as ps

SESSION_HEADER = {"X-Session-ID": "f" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _swe6_only_project():
    scope = {s: {"enabled": s == "swe6"} for s in ps.STAGES}
    p = creator_store.create_project("只有软测", project_type="unified", scope=scope)
    return p["project_id"]


def test_swe6_project_can_save_and_load_cases_without_aspice(client):
    pid = _swe6_only_project()
    res = creator_store.save_generated_cases(pid, [
        {"case_key": "FUNC_001", "description": "起流"}], version="v1")
    assert res["case_count"] == 1
    assert creator_store.load_test_cases(pid, "v1")[0]["case_id"] == "FUNC_001"


def test_swe6_project_can_set_profile_and_criteria(client):
    pid = _swe6_only_project()
    r = client.put(f"/api/projects/{pid}/profile",
                   json={"profile": "", "board": ""})
    assert r.status_code == 200
    r = client.get(f"/api/projects/{pid}/criteria")
    assert r.status_code == 200
    r = client.put(f"/api/projects/{pid}/criteria", json={"criteria": {}})
    assert r.status_code == 200


def test_swe6_project_stages_ready_with_no_aspice(client):
    pid = _swe6_only_project()
    creator_store.save_generated_cases(pid, [{"case_key": "FUNC_001"}], version="v1")
    r = client.get(f"/api/projects/{pid}/stages")
    assert r.status_code == 200
    body = r.json()
    assert body["stages"]["swe6"]["status"] == "ready"
    assert body["stages"]["swe1"]["status"] == "disabled"
    assert body["stages"]["swe6"]["warnings"] == []
    assert body["overall"]["completed"] == ["swe6"]


def test_swe6_project_listed_in_old_test_projects(client):
    """统一项目具备 test 能力，旧 /api/projects 列表仍可读到（不因 project_type=unified 丢失）。"""
    pid = _swe6_only_project()
    r = client.get("/api/projects")
    assert r.status_code == 200
    assert pid in [p["project_id"] for p in r.json()]


def test_legacy_aspice_project_swe6_upload_accepts_cases(client):
    """回归：老 aspice 项目（无 test 块、scope 全开）在 SWE.6 上传用例不应报「不是测试类型」。"""
    p = creator_store.create_project("老 ASPICE", project_type="aspice")
    pid = p["project_id"]
    assert "test" in ps.project_capabilities(creator_store.get_project(pid))
    r = client.put(f"/api/projects/{pid}/profile", json={"profile": "", "board": ""})
    assert r.status_code == 200, r.text
    r = client.get(f"/api/projects/{pid}/criteria")
    assert r.status_code == 200, r.text
    r = client.post("/api/cases/load-from-project", params={"project_id": pid})
    assert r.status_code == 404  # 尚无版本 → 404，而不是 400「不是测试类型」
