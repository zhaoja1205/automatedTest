"""阶段版本管理（人工保存版本号 / 冲突覆盖 / 激活 / 删除 / 快照隔离）。"""
from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from app.core import creator_store, stage_version_store

SESSION_HEADER = {"X-Session-ID": "f" * 32}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    base = tmp_path / "runtime" / "creator_projects"
    monkeypatch.setattr(creator_store, "BASE_DIR", str(base))
    from app.main import app
    return TestClient(app, headers=SESSION_HEADER)


def _new_project(project_type: str = "unified") -> str:
    return creator_store.create_project("stage-ver", project_type=project_type)["project_id"]


def _set_swe1(pid: str, content: dict) -> None:
    project = creator_store.get_project(pid)
    project.setdefault("aspice", creator_store._default_aspice())["swe1"] = content
    creator_store.save_project(project)


def _versions_url(pid: str, stage: str) -> str:
    return f"/api/projects/{pid}/stages/{stage}/versions"


def test_first_save_creates_snapshot_and_index(client):
    pid = _new_project()
    _set_swe1(pid, {"functions": [{"name": "A"}]})

    resp = client.post(_versions_url(pid, "swe1"),
                       json={"name": "V1.0", "note": "初始版本"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["saved"] is True
    assert body["overwritten"] is False
    version = body["version"]
    assert version["name"] == "V1.0"
    assert version["canonical"] == "v1.0"
    assert version["note"] == "初始版本"
    assert version["revision"] == 1
    assert version["active"] is True
    assert version["size"] > 0 and len(version["sha256"]) == 64

    snap_path = os.path.join(creator_store._project_dir(pid), "versions", "swe1", "v1.0.json")
    assert os.path.isfile(snap_path)
    snap = json.load(open(snap_path, encoding="utf-8"))
    assert snap["schema"] == 1
    assert snap["stage"] == "swe1"
    assert snap["version"] == "V1.0"
    assert snap["content"] == {"functions": [{"name": "A"}]}

    project = creator_store.get_project(pid)
    idx = project["stage_versions"]["swe1"]
    assert idx["active"] == "v1.0"
    assert idx["versions"]["v1.0"]["name"] == "V1.0"

    listing = client.get(_versions_url(pid, "swe1")).json()
    assert listing["stage"] == "swe1"
    assert listing["active"] == "v1.0"
    assert [v["name"] for v in listing["versions"]] == ["V1.0"]

    detail = client.get(f"{_versions_url(pid, 'swe1')}/V1.0").json()
    assert detail["content"] == {"functions": [{"name": "A"}]}
    assert detail["meta"]["name"] == "V1.0"


def test_duplicate_case_insensitive_returns_409_and_keeps_snapshot(client):
    pid = _new_project()
    _set_swe1(pid, {"functions": [{"name": "A"}]})
    assert client.post(_versions_url(pid, "swe1"),
                       json={"name": "V1.0", "note": "orig"}).status_code == 201
    snap_path = os.path.join(creator_store._project_dir(pid), "versions", "swe1", "v1.0.json")
    before = open(snap_path, "rb").read()

    _set_swe1(pid, {"functions": [{"name": "B"}]})
    resp = client.post(_versions_url(pid, "swe1"), json={"name": "v1.0", "note": "new"})
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["code"] == "version_exists"
    assert detail["stage"] == "swe1"
    assert detail["version"]["name"] == "V1.0"
    assert detail["version"]["note"] == "orig"
    assert detail["version"]["active"] is True
    assert open(snap_path, "rb").read() == before


def test_force_overwrite_bumps_revision_backs_up_history_and_audits(client):
    pid = _new_project()
    _set_swe1(pid, {"functions": [{"name": "A"}]})
    first = client.post(_versions_url(pid, "swe1"),
                        json={"name": "v1.0", "note": "orig"}).json()["version"]
    assert first["created_at"]

    _set_swe1(pid, {"functions": [{"name": "B"}]})
    resp = client.post(_versions_url(pid, "swe1"),
                       json={"name": "v1.0", "note": "更新内容", "force": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["overwritten"] is True
    version = body["version"]
    assert version["revision"] == 2
    assert version["note"] == "更新内容"
    assert version["created_at"] == first["created_at"]
    assert version["sha256"] != first["sha256"]

    snap_path = os.path.join(creator_store._project_dir(pid), "versions", "swe1", "v1.0.json")
    snap = json.load(open(snap_path, encoding="utf-8"))
    assert snap["content"] == {"functions": [{"name": "B"}]}
    backup = os.path.join(creator_store._project_dir(pid), "versions", "swe1",
                          ".history", "v1.0.rev1.json")
    assert os.path.isfile(backup)
    assert json.load(open(backup, encoding="utf-8"))["content"] == {"functions": [{"name": "A"}]}

    audit = os.path.join(creator_store._project_dir(pid), "versions", ".audit.jsonl")
    lines = [json.loads(x) for x in open(audit, encoding="utf-8") if x.strip()]
    assert any(x["action"] == "overwrite" and x["version"] == "v1.0" for x in lines)


@pytest.mark.parametrize("bad", ["", "   ", "a/b", "a\\b", "a:b", "..", ".", "a" * 65, "x*y"])
def test_invalid_version_name_returns_400(client, bad):
    pid = _new_project()
    resp = client.post(_versions_url(pid, "swe1"), json={"name": bad})
    assert resp.status_code == 400, f"{bad!r} -> {resp.status_code} {resp.text}"


def test_invalid_stage_returns_400(client):
    pid = _new_project()
    assert client.get(_versions_url(pid, "trace")).status_code == 400
    assert client.get(_versions_url(pid, "nope")).status_code == 400


def test_activate_restores_working_copy_and_active(client):
    pid = _new_project()
    _set_swe1(pid, {"functions": [{"name": "A"}]})
    client.post(_versions_url(pid, "swe1"), json={"name": "v1"})
    _set_swe1(pid, {"functions": [{"name": "B"}]})
    client.post(_versions_url(pid, "swe1"), json={"name": "v2"})
    assert creator_store.get_project(pid)["stage_versions"]["swe1"]["active"] == "v2"

    resp = client.post(f"{_versions_url(pid, 'swe1')}/V1/activate")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["active"] == "v1"
    assert body["active_name"] == "v1"
    assert [v["active"] for v in body["versions"] if v["name"] == "v1"] == [True]

    project = creator_store.get_project(pid)
    assert project["aspice"]["swe1"] == {"functions": [{"name": "A"}]}
    assert project["stage_versions"]["swe1"]["active"] == "v1"

    missing = client.post(f"{_versions_url(pid, 'swe1')}/v9/activate")
    assert missing.status_code == 404


def test_swe3_snapshot_excludes_engineering_and_activation_keeps_current(client):
    pid = _new_project()
    project = creator_store.get_project(pid)
    eng_v1 = {"zip_name": "a.zip", "uploaded_at": "2026-01-01 10:00:00",
              "total_files": 3, "root": "/tmp/eng1"}
    project["aspice"]["swe3"] = {
        "functions": [{"name": "F1"}],
        "push_d": {"engineering": eng_v1, "module_code_sources": {"F1": "x.c"}},
    }
    creator_store.save_project(project)
    client.post(_versions_url(pid, "swe3"), json={"name": "v1"})

    snap_path = os.path.join(creator_store._project_dir(pid), "versions", "swe3", "v1.json")
    snap = json.load(open(snap_path, encoding="utf-8"))
    assert "engineering" not in snap["content"].get("push_d", {})
    assert snap["content"]["push_d"]["module_code_sources"] == {"F1": "x.c"}
    assert snap["meta"]["refs"]["engineering"]["zip_name"] == "a.zip"

    # 当前工程换成 v2 后再激活旧版本，必须保留当前共享工程引用
    project = creator_store.get_project(pid)
    eng_v2 = {"zip_name": "b.zip", "uploaded_at": "2026-02-01 10:00:00",
              "total_files": 5, "root": "/tmp/eng2"}
    project["aspice"]["swe3"] = {
        "functions": [{"name": "F2"}],
        "push_d": {"engineering": eng_v2, "module_code_sources": {"F2": "y.c"}},
    }
    creator_store.save_project(project)

    resp = client.post(f"{_versions_url(pid, 'swe3')}/v1/activate")
    assert resp.status_code == 200, resp.text
    restored = creator_store.get_project(pid)["aspice"]["swe3"]
    assert restored["functions"] == [{"name": "F1"}]
    assert restored["push_d"]["engineering"] == eng_v2
    assert restored["push_d"]["module_code_sources"] == {"F1": "x.c"}


def test_delete_active_400_and_non_active_ok(client):
    pid = _new_project()
    _set_swe1(pid, {"functions": [{"name": "A"}]})
    client.post(_versions_url(pid, "swe1"), json={"name": "v1"})
    client.post(_versions_url(pid, "swe1"), json={"name": "v2"})

    resp = client.delete(f"{_versions_url(pid, 'swe1')}/v2")
    assert resp.status_code == 400

    resp = client.delete(f"{_versions_url(pid, 'swe1')}/v1")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "v1" in body["message"]
    assert [v["name"] for v in body["versions"]] == ["v2"]
    snap_path = os.path.join(creator_store._project_dir(pid), "versions", "swe1", "v1.json")
    assert not os.path.exists(snap_path)
    assert "v1" not in creator_store.get_project(pid)["stage_versions"]["swe1"]["versions"]

    assert client.delete(f"{_versions_url(pid, 'swe1')}/v1").status_code == 404


def test_swe4_swe5_snapshots_and_activation(client):
    pid = _new_project()
    project = creator_store.get_project(pid)
    project["unit"] = {"bindings": [{"dir": "/src/unit-a"}]}
    project["integration"] = {"bindings": [{"dir": "/src/int-a"}]}
    creator_store.save_project(project)

    assert client.post(_versions_url(pid, "swe4"), json={"name": "u1"}).status_code == 201
    assert client.post(_versions_url(pid, "swe5"), json={"name": "i1"}).status_code == 201

    project = creator_store.get_project(pid)
    project["unit"] = {"bindings": [{"dir": "/src/unit-b"}]}
    project["integration"] = {"bindings": [{"dir": "/src/int-b"}]}
    creator_store.save_project(project)

    assert client.post(f"{_versions_url(pid, 'swe4')}/u1/activate").status_code == 200
    assert client.post(f"{_versions_url(pid, 'swe5')}/i1/activate").status_code == 200
    project = creator_store.get_project(pid)
    assert project["unit"]["bindings"] == [{"dir": "/src/unit-a"}]
    assert project["integration"]["bindings"] == [{"dir": "/src/int-a"}]


def test_swe2_syncs_doc_meta_and_history(client):
    pid = _new_project()
    project = creator_store.get_project(pid)
    project["aspice"]["swe2"] = {
        "doc_meta": {"version": "old"},
        "history": [],
        "components": [],
    }
    creator_store.save_project(project)

    resp = client.post(_versions_url(pid, "swe2"),
                       json={"name": "V2.0", "note": "基线评审通过"})
    assert resp.status_code == 201, resp.text
    project = creator_store.get_project(pid)
    assert project["aspice"]["swe2"]["doc_meta"]["version"] == "V2.0"
    history = project["aspice"]["swe2"]["history"]
    assert history and history[-1]["version"] == "V2.0"
    assert history[-1]["change"] == "基线评审通过"

    snap = client.get(f"{_versions_url(pid, 'swe2')}/v2.0").json()
    assert snap["content"]["doc_meta"]["version"] == "V2.0"
    assert snap["content"]["history"][-1]["version"] == "V2.0"


def test_legacy_project_without_stage_versions(client):
    pid = _new_project()
    project = creator_store.get_project(pid)
    assert "stage_versions" not in project

    listing = client.get(_versions_url(pid, "swe1")).json()
    assert listing == {"stage": "swe1", "active": "", "versions": []}

    _set_swe1(pid, {"functions": [{"name": "A"}]})
    assert client.post(_versions_url(pid, "swe1"), json={"name": "v1"}).status_code == 201
    assert "stage_versions" in creator_store.get_project(pid)


def test_swe6_bridges_case_versions_and_activate_delete(client):
    pid = _new_project()
    creator_store.save_test_cases(
        pid, [{"case_id": "C001", "source_sheet": "功能测试"}], version="seed")
    # 让会话里有用例（load-from-project 会加载到 SessionState.test_cases）
    loaded = client.post("/api/cases/load-from-project",
                         params={"project_id": pid, "version": "seed"})
    assert loaded.status_code == 200, loaded.text

    resp = client.post(_versions_url(pid, "swe6"),
                       json={"name": "Release-A", "note": "首版"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["version"]["name"] == "Release-A"
    assert body["version"]["active"] is True

    case_path = os.path.join(creator_store.test_cases_dir(pid), "Release-A", "cases.json")
    assert os.path.isfile(case_path)
    project = creator_store.get_project(pid)
    assert project["test"]["active_case_version"] == "Release-A"
    assert project["stage_versions"]["swe6"]["active"] == "release-a"

    # 同名（大小写不敏感）冲突
    conflict = client.post(_versions_url(pid, "swe6"), json={"name": "release-a"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["version"]["name"] == "Release-A"

    listing = client.get(_versions_url(pid, "swe6")).json()
    assert listing["active"] == "release-a"
    names = {v["name"] for v in listing["versions"]}
    assert names == {"seed", "Release-A"}
    assert all(v["referenced_runs"] == 0 for v in listing["versions"])

    # 切换到 seed（激活旧版本）
    act = client.post(f"{_versions_url(pid, 'swe6')}/seed/activate")
    assert act.status_code == 200, act.text
    assert act.json()["active"] == "seed"
    assert creator_store.get_project(pid)["test"]["active_case_version"] == "seed"

    # active 不可删，非 active 可删
    assert client.delete(f"{_versions_url(pid, 'swe6')}/seed").status_code == 400
    deleted = client.delete(f"{_versions_url(pid, 'swe6')}/Release-A")
    assert deleted.status_code == 200, deleted.text
    assert not os.path.exists(os.path.join(creator_store.test_cases_dir(pid), "Release-A"))
    assert "release-a" not in creator_store.get_project(pid)["stage_versions"]["swe6"]["versions"]

    # 新会话（无当前用例）保存新版本 → 400
    empty = client.post(_versions_url(pid, "swe6"), json={"name": "empty"},
                        headers={"X-Session-ID": "g" * 32})
    assert empty.status_code == 400


def test_swe6_referenced_runs_blocks_delete_without_force(client, monkeypatch):
    pid = _new_project()
    creator_store.save_test_cases(
        pid, [{"case_id": "C001", "source_sheet": "功能测试"}], version="v1")
    creator_store.save_test_cases(
        pid, [{"case_id": "C002", "source_sheet": "功能测试"}], version="v2")
    monkeypatch.setattr(stage_version_store, "_referenced_runs",
                        lambda project_id, stage, version: 3 if version == "v1" else 0)

    listing = client.get(_versions_url(pid, "swe6")).json()
    by_name = {v["name"]: v for v in listing["versions"]}
    assert by_name["v1"]["referenced_runs"] == 3

    resp = client.delete(f"{_versions_url(pid, 'swe6')}/v1")
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["code"] == "version_referenced"
    assert detail["referenced_runs"] == 3
    assert os.path.isdir(os.path.join(creator_store.test_cases_dir(pid), "v1"))

    forced = client.delete(f"{_versions_url(pid, 'swe6')}/v1", params={"force": "true"})
    assert forced.status_code == 200, forced.text
    assert not os.path.exists(os.path.join(creator_store.test_cases_dir(pid), "v1"))
