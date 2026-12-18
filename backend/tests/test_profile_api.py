"""Phase 0：平台配置只读接口。

GET  /api/profiles                    列三层 profile
GET  /api/profiles/{layer}/{name}     读单个文件（含原文与校验结果）
POST /api/profiles/{layer}/{name}/validate  重新校验
GET  /api/profiles/resolve            按 project_id 合并预览
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core import creator_store, profile_schema

SESSION_HEADER = {"X-Session-ID": "b" * 32}


@pytest.fixture()
def profiles_dir(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_api_")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", d)
    # 板卡/profile 加载走 test_profile，两个模块的目录常量都要指向同一临时目录
    from app.core import test_profile

    monkeypatch.setattr(test_profile, "PROFILES_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def client(tmp_path, monkeypatch, profiles_dir):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    from app.main import app

    return TestClient(app)


def _write(root: str, rel: str, data) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            yaml.safe_dump(data, f, allow_unicode=True)


def _seed(root: str) -> None:
    _write(root, "defaults.yaml", {
        "name": "defaults",
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.8}},
        "oracles": {"fps": {"tolerance": 0.2}},
    })
    _write(root, "projects/chery.yaml", {
        "name": "chery",
        "criterion_mapping": {"log_keyword_present": {"threshold": 0.7}},
    })
    _write(root, "boards/imx728.yaml", {"name": "imx728"})


def test_list_profiles_returns_three_layers(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.get("/api/profiles", headers=SESSION_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["defaults"] == "defaults.yaml"
    assert data["projects"] == ["projects/chery.yaml"]
    assert data["boards"] == ["boards/imx728.yaml"]
    assert data["known_oracles"]


def test_get_profile_file_returns_text_and_validation(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.get("/api/profiles/projects/chery.yaml", headers=SESSION_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["path"] == "projects/chery.yaml"
    assert data["layer"] == "projects"
    assert "log_keyword_present" in data["content"]
    assert data["validation"]["ok"] is True


def test_get_profile_file_404(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.get("/api/profiles/projects/nope.yaml", headers=SESSION_HEADER)
    assert resp.status_code == 404


def test_get_profile_file_rejects_escape(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.get("/api/profiles/a/../../etc/passwd.yaml", headers=SESSION_HEADER)
    assert resp.status_code in (400, 404)


def test_validate_endpoint_reports_errors(client, profiles_dir):
    _seed(profiles_dir)
    _write(profiles_dir, "projects/bad.yaml", {
        "criterion_mapping": {"log_keyword_present": {"oracle": "telepathy"}},
    })
    resp = client.post("/api/profiles/projects/bad.yaml/validate", headers=SESSION_HEADER)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert any(i["code"] == "unknown_oracle" for i in body["issues"])


def test_resolve_by_project_id(client, profiles_dir):
    _seed(profiles_dir)
    project = creator_store.create_project("pf-proj", project_type="test")
    pid = project["project_id"]
    creator_store.set_project_profile(pid, profile="projects/chery.yaml")

    resp = client.get("/api/profiles/resolve", params={"project_id": pid}, headers=SESSION_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["merged"]["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.7
    assert data["origins"]["criterion_mapping.log_keyword_present.threshold"] == "projects/chery.yaml"
    assert data["layers"] == ["defaults.yaml", "projects/chery.yaml"]


def test_resolve_unknown_project_404(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.get("/api/profiles/resolve", params={"project_id": "nope"}, headers=SESSION_HEADER)
    assert resp.status_code == 404


def test_resolve_without_project_uses_defaults(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.get("/api/profiles/resolve", headers=SESSION_HEADER)
    assert resp.status_code == 200
    assert resp.json()["merged"]["name"] == "defaults"


# ---------- Phase 1：板卡层 ----------

REFERENCE_BOARD_PROFILE = """\
board:
  name: "新石器 Hirain BowNeo"
  host: "nvidia@192.168.100.30"
  password: "nvidia"
  workdir: "~/cbn"
  board_type: "linux"
middle:
  use_middle: false
  user: "tstj"
  host: "10.10.134.116"
  port: "10022"
  password: "123"
components:
  deserializer: "MAX96712"
  sensors_available: ["IMX728"]
usable_mask_positions: [3]
"""


def test_import_board_profile_endpoint(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.post(
        "/api/profiles/boards/hirain_bowneo.yaml/import-board-profile",
        params={"overwrite": "false"},
        files={"file": ("board_profile.yaml", REFERENCE_BOARD_PROFILE, "text/yaml")},
        headers=SESSION_HEADER,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["path"] == "boards/hirain_bowneo.yaml"
    assert body["overwritten"] is False
    assert body["validation"]["ok"] is True
    assert os.path.isfile(os.path.join(profiles_dir, "boards", "hirain_bowneo.yaml"))


def test_import_board_profile_conflict_409(client, profiles_dir):
    _seed(profiles_dir)
    body = {"file": ("board_profile.yaml", REFERENCE_BOARD_PROFILE, "text/yaml")}
    url = "/api/profiles/boards/hirain_bowneo.yaml/import-board-profile"
    assert client.post(url, files=body, headers=SESSION_HEADER).status_code == 200
    second = client.post(url, files=body, headers=SESSION_HEADER)
    assert second.status_code == 409

    forced = client.post(url, params={"overwrite": "true"}, files=body, headers=SESSION_HEADER)
    assert forced.status_code == 200
    assert forced.json()["overwritten"] is True


def test_import_board_profile_rejects_projects_layer(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.post(
        "/api/profiles/projects/x.yaml/import-board-profile",
        files={"file": ("b.yaml", REFERENCE_BOARD_PROFILE, "text/yaml")},
        headers=SESSION_HEADER,
    )
    assert resp.status_code == 400


def test_import_board_profile_rejects_bad_yaml(client, profiles_dir):
    _seed(profiles_dir)
    resp = client.post(
        "/api/profiles/boards/bad.yaml/import-board-profile",
        files={"file": ("b.yaml", "name: a\n  bad: [\n", "text/yaml")},
        headers=SESSION_HEADER,
    )
    assert resp.status_code == 400


def test_resolve_credentials_uses_board_password(client, profiles_dir):
    """板卡 profile 写明文密码时优先；留空则回落当前会话的 SSH 密码。"""
    _seed(profiles_dir)
    _write(profiles_dir, "boards/b1.yaml", {"name": "b1", "board": {"host": "nvidia@1.2.3.4", "password": "board-pw"}})
    _write(profiles_dir, "boards/b2.yaml", {"name": "b2", "board": {"host": "nvidia@1.2.3.4"}})
    _write(profiles_dir, "projects/p1.yaml", {"name": "p1", "board": "boards/b1.yaml"})
    _write(profiles_dir, "projects/p2.yaml", {"name": "p2", "board": "boards/b2.yaml"})

    project = creator_store.create_project("cred-proj", project_type="test")
    pid = project["project_id"]

    # 设置会话 SSH 配置（密码 ssh-pw）
    ssh = client.post("/api/ssh/config", json={"host": "9.9.9.9", "username": "root", "password": "ssh-pw"}, headers=SESSION_HEADER)
    assert ssh.status_code == 200

    creator_store.set_project_profile(pid, profile="projects/p1.yaml")
    r1 = client.get("/api/profiles/credentials", params={"project_id": pid}, headers=SESSION_HEADER)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["host"] == "1.2.3.4"
    assert d1["username"] == "nvidia"
    assert d1["password"] == "board-pw"
    assert d1["password_source"] == "board"

    creator_store.set_project_profile(pid, profile="projects/p2.yaml")
    r2 = client.get("/api/profiles/credentials", params={"project_id": pid}, headers=SESSION_HEADER)
    d2 = r2.json()
    assert d2["password"] == "ssh-pw"
    assert d2["password_source"] == "ssh"


def test_board_profile_page_lists_layers_after_import(client, profiles_dir):
    _seed(profiles_dir)
    client.post(
        "/api/profiles/boards/hirain_bowneo.yaml/import-board-profile",
        files={"file": ("board_profile.yaml", REFERENCE_BOARD_PROFILE, "text/yaml")},
        headers=SESSION_HEADER,
    )
    data = client.get("/api/profiles", headers=SESSION_HEADER).json()
    assert "boards/hirain_bowneo.yaml" in data["boards"]

