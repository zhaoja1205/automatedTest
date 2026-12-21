"""P2 阶段路由：/stages、/scope、/unit/bind、/integration/bind。"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store, project_schema as ps

SESSION_HEADER = {"X-Session-ID": "c" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _make(scope=None, **kw):
    p = creator_store.create_project("阶段路由", project_type="unified", scope=scope, **kw)
    return p["project_id"]


def test_stages_endpoint(client):
    pid = _make()
    r = client.get(f"/api/projects/{pid}/stages")
    assert r.status_code == 200
    body = r.json()
    assert set(body["stages"]) == set(ps.STAGES)
    assert body["overall"]["enabled"] == list(ps.STAGES)
    assert body["trace_policy"] == "loose"


def test_stages_404(client):
    assert client.get("/api/projects/nope/stages").status_code == 404


def test_get_and_put_scope(client):
    pid = _make()
    r = client.get(f"/api/projects/{pid}/scope")
    assert r.status_code == 200
    assert r.json()["scope"]["swe1"]["enabled"] is True

    new_scope = {s: {"enabled": s in ("swe3", "swe6")} for s in ps.STAGES}
    new_scope["swe3"]["entry"] = "standalone"
    r = client.put(f"/api/projects/{pid}/scope",
                   json={"scope": new_scope, "trace_policy": "strict"})
    assert r.status_code == 200
    body = r.json()
    assert body["scope"]["swe1"]["enabled"] is False
    assert body["scope"]["swe3"] == {"enabled": True, "entry": "standalone"}
    assert body["trace_policy"] == "strict"

    got = client.get(f"/api/projects/{pid}/scope").json()
    assert got["scope"]["swe6"]["enabled"] is True
    assert got["trace_policy"] == "strict"


def test_put_scope_rejects_invalid(client):
    pid = _make()
    r = client.put(f"/api/projects/{pid}/scope", json={"scope": {"swe9": {"enabled": True}}})
    assert r.status_code == 400
    r = client.put(f"/api/projects/{pid}/scope",
                   json={"scope": ps.default_scope(), "trace_policy": "weird"})
    assert r.status_code == 400
    r = client.put(f"/api/projects/{pid}/scope", json={"scope": "no"})
    assert r.status_code == 400


def test_put_scope_partial_trace_policy_only(client):
    pid = _make()
    r = client.put(f"/api/projects/{pid}/scope", json={"trace_policy": "strict"})
    assert r.status_code == 200
    body = r.json()
    assert body["trace_policy"] == "strict"
    assert body["scope"]["swe1"]["enabled"] is True


def test_bind_unit_and_unbind(client, tmp_path):
    pid = _make()
    d = tmp_path / "unit_tests"
    d.mkdir()
    r = client.put(f"/api/projects/{pid}/unit/bind", json={"test_root": str(d)})
    assert r.status_code == 200
    body = r.json()
    assert body["unit"] == {"enabled": True, "test_root": str(d)}
    assert body["scope"]["swe4"]["enabled"] is True

    got = creator_store.get_project(pid)
    assert got["unit"]["test_root"] == str(d)
    stages = client.get(f"/api/projects/{pid}/stages").json()
    assert stages["stages"]["swe4"]["status"] == "ready"

    r = client.put(f"/api/projects/{pid}/unit/bind", json={"test_root": ""})
    assert r.status_code == 200
    assert r.json()["unit"] == {"enabled": False, "test_root": ""}


def test_bind_unit_rejects_missing_dir(client, tmp_path):
    pid = _make()
    r = client.put(f"/api/projects/{pid}/unit/bind",
                   json={"test_root": str(tmp_path / "missing")})
    assert r.status_code == 400


def test_bind_integration(client, tmp_path):
    pid = _make()
    d = tmp_path / "int_tests"
    d.mkdir()
    r = client.put(f"/api/projects/{pid}/integration/bind", json={"test_root": str(d)})
    assert r.status_code == 200
    assert r.json()["integration"] == {"enabled": True, "test_root": str(d)}
    assert r.json()["scope"]["swe5"]["enabled"] is True
    assert client.put("/api/projects/nope/integration/bind",
                      json={"test_root": str(d)}).status_code == 404


def test_bind_does_not_override_other_scope(client, tmp_path):
    pid = _make({s: {"enabled": s == "swe6"} for s in ps.STAGES})
    d = tmp_path / "u"
    d.mkdir()
    client.put(f"/api/projects/{pid}/unit/bind", json={"test_root": str(d)})
    got = client.get(f"/api/projects/{pid}/scope").json()["scope"]
    assert got["swe6"]["enabled"] is True
    assert got["swe1"]["enabled"] is False
    assert got["swe4"]["enabled"] is True
