"""GET /api/projects/current：前端刷新后靠它恢复项目绑定。"""
import pytest
from fastapi.testclient import TestClient

from app.core import creator_store

SESSION_HEADER = {"X-Session-ID": "a" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    # history_store 等模块在 import 时也会创建 runtime 目录，统一挪到 tmp
    from app.main import app

    return TestClient(app)


def test_current_project_empty_when_unbound(client):
    resp = client.get("/api/projects/current", headers=SESSION_HEADER)
    assert resp.status_code == 200
    assert resp.json() == {"project_id": "", "name": "", "case_version": ""}


def test_current_project_reflects_loaded_version(client):
    project = creator_store.create_project("cur-proj", project_type="test")
    pid = project["project_id"]
    creator_store.save_test_cases(
        pid, [{"case_id": "C001", "source_sheet": "功能测试"}], version="v1"
    )
    creator_store.save_test_cases(
        pid, [{"case_id": "C002", "source_sheet": "功能测试"}], version="v2"
    )

    # 加载指定版本 → 会话绑定到该项目该版本
    resp = client.post(
        "/api/cases/load-from-project",
        params={"project_id": pid, "version": "v1"},
        headers=SESSION_HEADER,
    )
    assert resp.status_code == 200, resp.text

    resp = client.get("/api/projects/current", headers=SESSION_HEADER)
    assert resp.json() == {"project_id": pid, "name": "cur-proj", "case_version": "v1"}


def test_loading_version_switches_active(client):
    """点击加载某个版本 → 该版本同时成为项目生效版本，项目页只剩一个高亮。"""
    project = creator_store.create_project("act-proj", project_type="test")
    pid = project["project_id"]
    creator_store.save_test_cases(pid, [{"case_id": "C001"}], version="v1")
    creator_store.save_test_cases(pid, [{"case_id": "C002"}], version="v2")
    assert creator_store.get_project(pid)["test"]["active_case_version"] == "v2"

    resp = client.post(
        "/api/cases/load-from-project",
        params={"project_id": pid, "version": "v1"},
        headers=SESSION_HEADER,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] == "v1"
    assert resp.json()["active_version"] == "v1"

    versions = client.get(
        f"/api/projects/{pid}/case-versions", headers=SESSION_HEADER
    ).json()
    assert versions["active"] == "v1"
    assert sorted(versions["versions"]) == ["v1", "v2"]


def test_loading_without_set_active_keeps_active(client):
    """显式 set_active=false 时只加载，不改项目生效版本。"""
    project = creator_store.create_project("keep-act", project_type="test")
    pid = project["project_id"]
    creator_store.save_test_cases(pid, [{"case_id": "C001"}], version="v1")
    creator_store.save_test_cases(pid, [{"case_id": "C002"}], version="v2")

    resp = client.post(
        "/api/cases/load-from-project",
        params={"project_id": pid, "version": "v1", "set_active": "false"},
        headers=SESSION_HEADER,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["active_version"] == "v2"
    assert creator_store.get_project(pid)["test"]["active_case_version"] == "v2"


def test_current_project_survives_deleted_project(client):
    project = creator_store.create_project("gone-proj", project_type="test")
    pid = project["project_id"]
    creator_store.save_test_cases(pid, [{"case_id": "C001"}], version="v1")
    client.post(
        "/api/cases/load-from-project",
        params={"project_id": pid},
        headers=SESSION_HEADER,
    )
    creator_store.delete_project(pid)

    resp = client.get("/api/projects/current", headers=SESSION_HEADER)
    # 悬空 ID 仍返回，name 为空，前端降级展示而不再报"未绑定"
    assert resp.status_code == 200
    assert resp.json()["project_id"] == pid
    assert resp.json()["name"] == ""
