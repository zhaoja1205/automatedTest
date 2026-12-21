"""P5 平台模板：platform_store + /api/platforms/* + /api/projects/from-platform。

需求（方案 §7）：
- 平台模板存 runtime/platforms/<name>/：platform.yaml + board.yaml + criteria.yaml + case_templates/
- GET /api/platforms、GET/POST/DELETE /api/platforms/{name}
- POST /api/projects/from-platform 一键建项目：复制 board/criteria 到项目 test，默认 scope 六阶段全开
- 改平台默认后新项目生效，老项目不受影响
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store, platform_store

SESSION_HEADER = {"X-Session-ID": "d" * 32}


@pytest.fixture()
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(platform_store, "BASE_DIR", str(tmp_path / "platforms"))
    return tmp_path


@pytest.fixture()
def client(base):
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


PLATFORM_PAYLOAD = {
    "description": "测试平台",
    "board": {
        "name": "测试板卡",
        "host": "nvidia@10.0.0.9",
        "components": {"sensor": ["imx728"]},
        "mask_positions": ["R1"],
    },
    "criteria": {
        "criterion_mapping": {"log_keyword_present": {"threshold": 0.9}},
        "oracles": {"fps": {"stable_min": 25.0}},
        "semantic_hints": {"fps": "帧率"},
    },
    "case_templates": [
        {"id": "default", "category": "functional", "name": "默认功能模板",
         "generator": "functional", "params": {"raw": True}, "version": 1},
        {"id": "fault-1", "category": "fault", "name": "默认故障模板",
         "generator": "fault", "params": {}, "version": 1},
    ],
    "defaults": {"ssh_host": "nvidia@10.0.0.9"},
}


def test_platform_crud(client):
    r = client.get("/api/platforms")
    assert r.status_code == 200
    assert r.json()["platforms"] == []

    r = client.post("/api/platforms/hirain_bowneo", json=PLATFORM_PAYLOAD)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "hirain_bowneo"
    assert body["description"] == "测试平台"

    # 落盘结构：platform.yaml / board.yaml / criteria.yaml / case_templates/*.json
    d = os.path.join(platform_store.BASE_DIR, "hirain_bowneo")
    assert os.path.isfile(os.path.join(d, "platform.yaml"))
    assert os.path.isfile(os.path.join(d, "board.yaml"))
    assert os.path.isfile(os.path.join(d, "criteria.yaml"))
    assert os.path.isfile(os.path.join(d, "case_templates", "functional-default.json"))

    listed = client.get("/api/platforms").json()["platforms"]
    assert [p["name"] for p in listed] == ["hirain_bowneo"]

    got = client.get("/api/platforms/hirain_bowneo")
    assert got.status_code == 200
    full = got.json()
    assert full["board"]["host"] == "nvidia@10.0.0.9"
    assert full["criteria"]["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.9
    assert sorted(t["id"] for t in full["case_templates"]) == ["default", "fault-1"]
    assert full["pending_fields"] == []

    assert client.get("/api/platforms/nope").status_code == 404
    assert client.delete("/api/platforms/nope").status_code == 404
    assert client.delete("/api/platforms/hirain_bowneo").status_code == 200
    assert client.get("/api/platforms").json()["platforms"] == []


def test_platform_rejects_bad_name(client):
    assert client.post("/api/platforms/../evil", json=PLATFORM_PAYLOAD).status_code in (400, 404)
    assert client.post("/api/platforms/bad name", json=PLATFORM_PAYLOAD).status_code == 400


def test_platform_pending_fields_from_placeholder(client):
    payload = dict(PLATFORM_PAYLOAD)
    payload["board"] = {"name": "板卡", "usable_mask_positions": "<★需实测>"}
    r = client.post("/api/platforms/pending_demo", json=payload)
    assert r.status_code == 200
    got = client.get("/api/platforms/pending_demo").json()
    assert got["pending_fields"] == ["usable_mask_positions"]


def test_project_from_platform(client):
    client.post("/api/platforms/hirain_bowneo", json=PLATFORM_PAYLOAD)
    r = client.post("/api/projects/from-platform", json={
        "name": "新项目", "project_code": "PREDEV", "platform": "hirain_bowneo",
    })
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["name"] == "新项目"
    assert p["project_code"] == "PREDEV"
    assert p["platform"] == "hirain_bowneo"
    assert p["project_type"] == "unified"
    assert all(v["enabled"] for v in p["scope"].values())
    assert p["test"]["criteria"]["board"]["host"] == "nvidia@10.0.0.9"
    assert p["test"]["criteria"]["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.9
    assert p["test"]["platform"] == "hirain_bowneo"

    # 落盘后可读回
    pid = p["project_id"]
    got = client.get(f"/api/projects/{pid}").json()
    assert got["platform"] == "hirain_bowneo"
    assert got["test"]["criteria"]["oracles"]["fps"]["stable_min"] == 25.0

    # 自定义 scope
    r = client.post("/api/projects/from-platform", json={
        "name": "只要软测", "project_code": "P2", "platform": "hirain_bowneo",
        "scope": {"swe1": {"enabled": False}, "swe6": {"enabled": True}},
    })
    assert r.status_code == 200
    scope = r.json()["scope"]
    assert scope["swe1"]["enabled"] is False
    assert scope["swe6"]["enabled"] is True


def test_project_from_platform_errors(client):
    assert client.post("/api/projects/from-platform", json={"name": "", "platform": "hirain_bowneo"}).status_code == 400
    assert client.post("/api/projects/from-platform", json={"name": "x", "platform": "nope"}).status_code == 404
    assert client.post("/api/projects/from-platform", json={"name": "无平台"}).status_code == 400


def test_platform_change_only_affects_new_projects(client):
    client.post("/api/platforms/hirain_bowneo", json=PLATFORM_PAYLOAD)
    p1 = client.post("/api/projects/from-platform", json={
        "name": "老项目", "project_code": "OLD", "platform": "hirain_bowneo",
    }).json()

    changed = dict(PLATFORM_PAYLOAD)
    changed["criteria"] = {"oracles": {"fps": {"stable_min": 30.0}}}
    client.post("/api/platforms/hirain_bowneo", json=changed)

    p2 = client.post("/api/projects/from-platform", json={
        "name": "新项目", "project_code": "NEW", "platform": "hirain_bowneo",
    }).json()
    assert p2["test"]["criteria"]["oracles"]["fps"]["stable_min"] == 30.0

    old = client.get(f"/api/projects/{p1['project_id']}").json()
    assert old["test"]["criteria"]["oracles"]["fps"]["stable_min"] == 25.0


def test_create_project_with_platform_and_scope(client):
    client.post("/api/platforms/hirain_bowneo", json=PLATFORM_PAYLOAD)
    r = client.post("/api/projects", json={
        "name": "扩展创建", "project_code": "EXT", "platform": "hirain_bowneo",
    })
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["project_code"] == "EXT"
    assert p["platform"] == "hirain_bowneo"
    assert p["test"]["criteria"]["board"]["host"] == "nvidia@10.0.0.9"
