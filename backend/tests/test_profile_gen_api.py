"""Phase 3.4：生成 & 探测回填接口。

POST /api/profiles/generate   平台 JSON → 骨架 + 判据草稿（落 _drafts/）
POST /api/profiles/probe      连板探测回填 ★ 字段（测试里替换 runner，不真连）
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core import creator_store, profile_gen, profile_schema, probe_board

SESSION_HEADER = {"X-Session-ID": "c" * 32}

PLATFORM = {
    "platformConfigs": [{
        "deviceBlocks": [{
            "deserializer": "MAX96724_Fusa_nv",
            "cameraModules": [{
                "serializers": [{"name": "MAX96717"}],
                "sensors": [{"id": 0, "name": "IMX728"}],
            }],
        }],
    }],
}

CMD = '-c test -m "0x0001 0 0x0010 0" -p 4'


@pytest.fixture()
def profiles_dir(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_gen_api_")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", d)
    from app.core import test_profile

    monkeypatch.setattr(test_profile, "PROFILES_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def client(tmp_path, monkeypatch, profiles_dir):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    from app.main import app

    return TestClient(app)


class TestGenerateEndpoint:
    def test_generates_skeleton_and_draft(self, client, profiles_dir):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "name": "gen-x", "host": "10.0.0.5"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["skeleton"]["components"]["deserializer"] == "MAX96724"
        assert body["skeleton"]["components"]["sensors_available"] == ["IMX728"]
        assert "usable_mask_positions" in body["pending_fields"]
        assert body["draft"]["path"].startswith("_drafts/boards/")
        assert os.path.isfile(os.path.join(profiles_dir, body["draft"]["path"]))

    def test_platform_path_missing_404(self, client, profiles_dir):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                           json={"platform_path": "/nope/platform.json"})
        assert resp.status_code == 404

    def test_no_input_400(self, client, profiles_dir):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER, json={})
        assert resp.status_code == 400

    def test_bad_layer_400(self, client, profiles_dir):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "layer": "defaults"})
        assert resp.status_code == 400

    def test_save_false_writes_nothing(self, client, profiles_dir):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "save": False})
        assert resp.status_code == 200
        assert "draft" not in resp.json()
        assert not os.path.isdir(os.path.join(profiles_dir, "_drafts"))

    def test_draft_keeps_pending_marks(self, client, profiles_dir):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "name": "gen-y"})
        path = os.path.join(profiles_dir, resp.json()["draft"]["path"])
        data = yaml.safe_load(open(path, encoding="utf-8"))
        # 实测字段不臆测：骨架落盘时仍是空/占位
        assert data["usable_mask_positions"] == []
        assert data["board"]["host"] == profile_gen.PENDING_MARK

    def test_case_files_feed_criteria(self, client, profiles_dir, tmp_path):
        resp = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "case_files": [], "save": False})
        body = resp.json()
        assert body["criteria"]["total_cases"] == 0
        assert body["criteria"]["warnings"]


class TestProbeEndpoint:
    @pytest.fixture()
    def fake_runner(self, monkeypatch):
        calls = []

        def runner(cmd):
            calls.append(cmd)
            if '-m "0 0 0x0001 0"' in cmd:
                return "MAX96712: Revision 5 detected\nIMX728 detected\nstreaming\n"
            return "Master start failed. status: 6\n"

        monkeypatch.setattr(probe_board, "make_ssh_runner",
                            lambda *a, **k: runner)
        return calls

    def test_fills_usable_positions(self, client, profiles_dir, fake_runner):
        resp = client.post("/api/profiles/probe", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "stream_cmd": CMD,
                                 "name": "probe-x"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["usable_mask_positions"] == [3]
        assert body["mask_positions"]["1"]["status"] == "unavailable"
        assert "6" in body["mask_positions"]["1"]["note"]
        assert body["probe"]["probed_at"]

    def test_accepts_existing_skeleton(self, client, profiles_dir, fake_runner):
        gen = client.post("/api/profiles/generate", headers=SESSION_HEADER,
                          json={"platform": PLATFORM, "name": "probe-y",
                                "save": False}).json()
        resp = client.post("/api/profiles/probe", headers=SESSION_HEADER,
                           json={"skeleton": gen["skeleton"], "stream_cmd": CMD})
        assert resp.status_code == 200
        assert "usable_mask_positions" not in resp.json()["pending_fields"]

    def test_saves_draft(self, client, profiles_dir, fake_runner):
        resp = client.post("/api/profiles/probe", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "stream_cmd": CMD,
                                 "name": "probe-saved"})
        body = resp.json()
        assert body["draft"]["path"].startswith("_drafts/boards/")
        saved = yaml.safe_load(open(os.path.join(profiles_dir, body["draft"]["path"]),
                                    encoding="utf-8"))
        assert saved["usable_mask_positions"] == [3]

    def test_missing_stream_cmd_400(self, client, profiles_dir):
        resp = client.post("/api/profiles/probe", headers=SESSION_HEADER,
                           json={"platform": PLATFORM})
        assert resp.status_code == 400

    def test_ssh_failure_502(self, client, profiles_dir, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("SSH 连接失败：认证错误")

        monkeypatch.setattr(probe_board, "make_ssh_runner", boom)
        resp = client.post("/api/profiles/probe", headers=SESSION_HEADER,
                           json={"platform": PLATFORM, "stream_cmd": CMD})
        assert resp.status_code == 502
        assert "SSH" in resp.json()["detail"]

    def test_requires_session_header(self, client, profiles_dir):
        resp = client.post("/api/profiles/probe", json={"stream_cmd": CMD})
        assert resp.status_code in (400, 401, 403, 422)
