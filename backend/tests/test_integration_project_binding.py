"""P2 SWE.5 项目绑定：/api/casegen/integration-test/* 可选 project_id。"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store

SESSION_HEADER = {"X-Session-ID": "e" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "projects"))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _make_suite(root):
    root.mkdir(parents=True, exist_ok=True)
    (root / "run.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    (root / "mirror").mkdir(exist_ok=True)
    (root / "mirror" / "a.c").write_text("int a(void){return 0;}\n", encoding="utf-8")
    (root / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    return root


def _make_project(test_root):
    p = creator_store.create_project("集成绑定", project_type="unified")
    pid = p["project_id"]
    p["integration"] = {"enabled": True, "test_root": str(test_root)}
    creator_store.save_project(p)
    return pid


def test_scan_without_project_id_keeps_old_behavior(client, tmp_path):
    root = _make_suite(tmp_path / "standalone")
    r = client.post("/api/casegen/integration-test/scan", json={"directory": str(root)})
    assert r.status_code == 200
    assert os.path.abspath(r.json()["directory"]) == str(root)


def test_scan_with_project_id_uses_bound_root(client, tmp_path):
    root = _make_suite(tmp_path / "project_int")
    pid = _make_project(root)
    r = client.post("/api/casegen/integration-test/scan",
                    json={"directory": "", "project_id": pid})
    assert r.status_code == 200
    assert os.path.abspath(r.json()["directory"]) == str(root)
    assert r.json()["categories"][0]["name"] == "集成测试"


def test_scan_with_unbound_project_is_400(client):
    p = creator_store.create_project("未绑定", project_type="unified")
    r = client.post("/api/casegen/integration-test/scan",
                    json={"directory": "", "project_id": p["project_id"]})
    assert r.status_code == 400


def test_report_rejects_case_outside_project_root(client, tmp_path):
    root = _make_suite(tmp_path / "project_int")
    pid = _make_project(root)
    client.post("/api/casegen/integration-test/scan", json={"directory": "", "project_id": pid})
    outside = _make_suite(tmp_path / "outside")
    r = client.get("/api/casegen/integration-test/report",
                   params={"case_directory": str(outside), "project_id": pid})
    assert r.status_code == 400
    r2 = client.get("/api/casegen/integration-test/report",
                    params={"case_directory": str(root), "project_id": pid})
    assert r2.status_code == 200
