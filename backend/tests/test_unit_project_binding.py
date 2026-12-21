"""P2 SWE.4 项目绑定：/api/casegen/unit-test/* 可选 project_id。"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store

SESSION_HEADER = {"X-Session-ID": "d" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "projects"))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _make_case_dir(root, name="Module1/Device1/Case1"):
    case = root / name
    case.mkdir(parents=True, exist_ok=True)
    (case / "run.sh").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    (case / "test.cpp").write_text("int main(){return 0;}\n", encoding="utf-8")
    return case


def _make_project(test_root):
    p = creator_store.create_project("单测绑定", project_type="unified")
    pid = p["project_id"]
    p["unit"] = {"enabled": True, "test_root": str(test_root)}
    creator_store.save_project(p)
    return pid


def test_scan_without_project_id_keeps_old_behavior(client, tmp_path):
    root = tmp_path / "standalone"
    _make_case_dir(root)
    r = client.post("/api/casegen/unit-test/scan", json={"directory": str(root)})
    assert r.status_code == 200
    assert os.path.abspath(r.json()["directory"]) == str(root)


def test_scan_with_project_id_uses_bound_root(client, tmp_path):
    root = tmp_path / "project_unit"
    _make_case_dir(root)
    pid = _make_project(root)
    r = client.post("/api/casegen/unit-test/scan",
                    json={"directory": "", "project_id": pid})
    assert r.status_code == 200
    assert os.path.abspath(r.json()["directory"]) == str(root)
    assert r.json()["totals"].get("case_count", 0) >= 1


def test_scan_with_unbound_project_is_400(client):
    p = creator_store.create_project("未绑定", project_type="unified")
    r = client.post("/api/casegen/unit-test/scan",
                    json={"directory": "", "project_id": p["project_id"]})
    assert r.status_code == 400


def test_scan_with_unknown_project_is_404(client):
    r = client.post("/api/casegen/unit-test/scan",
                    json={"directory": "", "project_id": "nope"})
    assert r.status_code == 404


def test_report_rejects_case_outside_project_root(client, tmp_path):
    root = tmp_path / "project_unit"
    case = _make_case_dir(root)
    pid = _make_project(root)
    client.post("/api/casegen/unit-test/scan", json={"directory": "", "project_id": pid})

    outside = _make_case_dir(tmp_path / "outside")
    r = client.get("/api/casegen/unit-test/report",
                   params={"case_directory": str(outside), "project_id": pid})
    assert r.status_code == 400
    r2 = client.get("/api/casegen/unit-test/report",
                    params={"case_directory": str(case), "project_id": pid})
    assert r2.status_code == 200
