"""SWE.2/SWE.3 共享工程代码状态、保存安全与直传原子性。

覆盖方案 P0/P1/P2：
  - GET /engineering/state 以磁盘 meta / scan_cache 为事实源
  - 整包保存 / save_swe3 不允许客户端旧 push_d 覆盖服务端
  - tree start/chunk/abort/finish 原子替换，不破坏旧工程
  - _heal_engineering 从 scan_cache 重建 scan_indices
  - POST /engineering/repair 强制对齐
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.api import aspice_routes
from app.core import creator_store, engineering_store

SESSION_HEADER = {"X-Session-ID": "e" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    base = tmp_path / "runtime" / "creator_projects"
    monkeypatch.setattr(creator_store, "BASE_DIR", str(base))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _new_project(name: str = "eng-shared") -> str:
    project = creator_store.create_project(name, project_type="unified")
    return project["project_id"]


def _write_disk_meta(pid: str, files: dict[str, bytes] | None = None,
                     meta: dict | None = None) -> dict:
    root = engineering_store.engineering_root(pid)
    import os
    os.makedirs(root, exist_ok=True)
    for rel, data in (files or {"src/a.c": b"int a(void){return 0;}"}).items():
        dest = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(data)
    m = meta or {
        "zip_name": "disk.zip",
        "uploaded_at": "2026-01-01 10:00:00",
        "include_root": "include",
        "code_roots": ["src"],
        "total_files": 1,
        "total_bytes": 25,
        "sdk_files": 0,
        "custom_files": 1,
        "file_tree_sample": ["src/a.c"],
    }
    with open(engineering_store.engineering_meta_path(pid), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False)
    return m


def _seed_project_push_d(pid: str, push_d: dict) -> None:
    p = creator_store.get_project(pid)
    p.setdefault("aspice", {}).setdefault("swe3", {})["push_d"] = push_d
    creator_store.save_project(p)


def test_state_endpoint_reports_disk_meta_and_downstream(client):
    pid = _new_project()
    meta = _write_disk_meta(pid)
    engineering_store.write_scan_cache(pid, "A001", {
        "component_id": "A001",
        "scanned_at": "2026-01-01 10:01:00",
        "scanner_version": "regex-1.2",
        "stats": {"total_files": 1},
        "files": [],
    })
    _seed_project_push_d(pid, {
        "has_camera_security": True,
        "engineering": meta,
        "module_code_sources": [
            {"component_id": "A001", "path_patterns": [{"pattern": "src/*.c", "exclude": False}]},
            {"component_id": "A002", "path_patterns": []},
        ],
        "scan_indices": [{"component_id": "A001", "stats": {"total_files": 1}}],
        "focus_functions": [
            {"component_id": "A001", "focused_keys": ["k1", "k2"], "manual_additions": ["k3"]},
        ],
    })
    r = client.get(f"/api/aspice/projects/{pid}/engineering/state")
    assert r.status_code == 200
    data = r.json()
    assert data["uploaded"] is True
    assert data["meta"]["total_files"] == 1
    assert data["downstream"] == {
        "module_code_sources": 1,
        "scan_indices": 1,
        "focus_functions": 3,
    }
    assert data["scan_ready"] is True
    assert data["needs_repair"] is False
    assert data["upload_state"] == "idle"


def test_state_endpoint_flags_needs_repair_when_push_d_stale(client):
    pid = _new_project()
    _write_disk_meta(pid)
    _seed_project_push_d(pid, {
        "has_camera_security": True,
        "engineering": {"zip_name": "old.zip", "total_files": 1},
        "module_code_sources": [],
        "scan_indices": [],
        "focus_functions": [],
    })
    r = client.get(f"/api/aspice/projects/{pid}/engineering/state")
    assert r.status_code == 200
    data = r.json()
    assert data["uploaded"] is True
    assert data["needs_repair"] is True
    assert data["meta"]["zip_name"] == "disk.zip"


def test_save_aspice_project_preserves_server_push_d(client):
    pid = _new_project()
    _seed_project_push_d(pid, {
        "has_camera_security": True,
        "engineering": {"zip_name": "server.zip", "total_files": 7},
        "scan_indices": [{"component_id": "A001", "stats": {"total_files": 7}}],
        "focus_functions": [],
        "module_code_sources": [],
    })
    r = client.put(f"/api/aspice/projects/{pid}", json={
        "swe3": {
            "overview": {"summary": "updated"},
            "push_d": {"engineering": None, "scan_indices": []},
        },
    })
    assert r.status_code == 200
    p = creator_store.get_project(pid)
    push_d = p["aspice"]["swe3"]["push_d"]
    assert push_d["engineering"]["zip_name"] == "server.zip"
    assert push_d["engineering"]["total_files"] == 7
    assert len(push_d["scan_indices"]) == 1
    assert p["aspice"]["swe3"]["overview"]["summary"] == "updated"


def test_save_swe3_ignores_push_d(client):
    pid = _new_project()
    _seed_project_push_d(pid, {
        "has_camera_security": True,
        "engineering": {"zip_name": "server.zip", "total_files": 7},
        "scan_indices": [],
        "focus_functions": [],
        "module_code_sources": [],
    })
    r = client.put(f"/api/aspice/projects/{pid}/swe3", json={
        "overview": {"summary": "updated"},
        "push_d": {"engineering": None},
    })
    assert r.status_code == 200
    p = creator_store.get_project(pid)
    assert p["aspice"]["swe3"]["push_d"]["engineering"]["total_files"] == 7
    assert p["aspice"]["swe3"]["overview"]["summary"] == "updated"


def test_tree_upload_is_atomic_and_abort_keeps_old(client):
    pid = _new_project()
    old_meta = _write_disk_meta(pid, {"src/old.c": b"old"}, {
        "zip_name": "old.zip", "uploaded_at": "2026-01-01", "total_files": 1,
    })
    _seed_project_push_d(pid, {
        "has_camera_security": True,
        "engineering": old_meta,
        "scan_indices": [{"component_id": "A001", "stats": {"total_files": 1}}],
        "module_code_sources": [
            {"component_id": "A001", "path_patterns": [{"pattern": "src/*.c", "exclude": False}],
             "scan_hit_count": 1, "last_scanned_at": "2026-01-01"},
        ],
        "focus_functions": [],
    })

    # start 不动旧工程，只进入 uploading
    r = client.post(f"/api/aspice/projects/{pid}/swe3/engineering/tree/start")
    assert r.status_code == 200
    assert r.json()["upload_state"] == "uploading"
    assert engineering_store.is_tree_uploading(pid)
    assert open(engineering_store.engineering_root(pid) + "/src/old.c", "rb").read() == b"old"
    st = client.get(f"/api/aspice/projects/{pid}/engineering/state").json()
    assert st["uploaded"] is True
    assert st["upload_state"] == "uploading"
    assert st["meta"]["zip_name"] == "old.zip"

    # chunk 写暂存，旧工程仍不变
    r = client.post(
        f"/api/aspice/projects/{pid}/swe3/engineering/tree/chunk",
        files=[("files", ("new.c", b"new", "text/plain"))],
        data={"paths": "src/new.c"},
    )
    assert r.status_code == 200
    assert r.json()["written"] == 1
    assert open(engineering_store.engineering_root(pid) + "/src/old.c", "rb").read() == b"old"

    # abort 只删暂存，旧工程和 push_d 不变
    r = client.post(f"/api/aspice/projects/{pid}/swe3/engineering/tree/abort")
    assert r.status_code == 200
    assert not engineering_store.is_tree_uploading(pid)
    assert open(engineering_store.engineering_root(pid) + "/src/old.c", "rb").read() == b"old"
    p = creator_store.get_project(pid)
    assert p["aspice"]["swe3"]["push_d"]["engineering"]["zip_name"] == "old.zip"

    # 新一轮 finish：替换旧工程、清扫描索引、保留 glob 并清零统计
    assert client.post(f"/api/aspice/projects/{pid}/swe3/engineering/tree/start").status_code == 200
    r = client.post(
        f"/api/aspice/projects/{pid}/swe3/engineering/tree/chunk",
        files=[("files", ("new.c", b"new", "text/plain"))],
        data={"paths": "src/new.c"},
    )
    assert r.status_code == 200
    r = client.post(
        f"/api/aspice/projects/{pid}/swe3/engineering/tree/finish",
        params={"workspace_name": "ws"},
    )
    assert r.status_code == 200
    meta = r.json()
    assert meta["zip_name"] == "[dir] ws"
    assert meta["total_files"] == 1
    assert meta["upload_state"] == "idle"
    assert not engineering_store.is_tree_uploading(pid)
    assert not __import__("os").path.exists(engineering_store.engineering_root(pid) + "/src/old.c")
    assert open(engineering_store.engineering_root(pid) + "/src/new.c", "rb").read() == b"new"
    p = creator_store.get_project(pid)
    push_d = p["aspice"]["swe3"]["push_d"]
    assert push_d["engineering"]["zip_name"] == "[dir] ws"
    assert push_d["scan_indices"] == []
    src = push_d["module_code_sources"][0]
    assert src["path_patterns"]
    assert src["scan_hit_count"] == 0
    assert src["last_scanned_at"] is None


def test_tree_finish_empty_staging_fails_and_keeps_old(client):
    pid = _new_project()
    _write_disk_meta(pid)
    assert client.post(f"/api/aspice/projects/{pid}/swe3/engineering/tree/start").status_code == 200
    r = client.post(f"/api/aspice/projects/{pid}/swe3/engineering/tree/finish")
    assert r.status_code == 400
    assert open(engineering_store.engineering_root(pid) + "/src/a.c", "rb").read()
    assert engineering_store.read_meta(pid) is not None


def test_heal_engineering_rebuilds_scan_indices_from_cache(client):
    pid = _new_project()
    _write_disk_meta(pid)
    engineering_store.write_scan_cache(pid, "A001", {
        "component_id": "A001",
        "scanned_at": "2026-01-02 00:00:00",
        "scanner_version": "regex-1.2",
        "stats": {"total_files": 3, "total_functions": 4},
        "files": [],
    })
    push_d = {
        "has_camera_security": True,
        "engineering": None,
        "module_code_sources": [],
        "scan_indices": [],
        "focus_functions": [],
    }
    changed = aspice_routes._heal_engineering(pid, push_d)
    assert changed is True
    assert push_d["engineering"]["zip_name"] == "disk.zip"
    assert len(push_d["scan_indices"]) == 1
    assert push_d["scan_indices"][0]["component_id"] == "A001"
    assert push_d["scan_indices"][0]["stats"]["total_files"] == 3


def test_repair_endpoint_aligns_meta_and_scan_indices(client):
    pid = _new_project()
    meta = _write_disk_meta(pid)
    engineering_store.write_scan_cache(pid, "A001", {
        "component_id": "A001",
        "scanned_at": "2026-01-02 00:00:00",
        "scanner_version": "regex-1.2",
        "stats": {"total_files": 3},
        "files": [],
    })
    _seed_project_push_d(pid, {
        "has_camera_security": True,
        "engineering": {"zip_name": "stale.zip", "total_files": 999},
        "module_code_sources": [
            {"component_id": "A001", "path_patterns": [{"pattern": "src/*.c", "exclude": False}],
             "scan_hit_count": 0, "last_scanned_at": None},
        ],
        "scan_indices": [],
        "focus_functions": [],
    })
    r = client.post(f"/api/aspice/projects/{pid}/engineering/repair")
    assert r.status_code == 200
    data = r.json()
    assert data["repaired"] is True
    assert data["needs_repair"] is False
    assert data["meta"]["zip_name"] == meta["zip_name"]
    assert len(data["scan_indices"]) == 1
    p = creator_store.get_project(pid)
    push_d = p["aspice"]["swe3"]["push_d"]
    assert push_d["engineering"]["zip_name"] == "disk.zip"
    assert push_d["scan_indices"][0]["component_id"] == "A001"
    assert push_d["module_code_sources"][0]["scan_hit_count"] == 3
