"""差异表单接口：字段清单 + 草稿生成。"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core import profile_schema

SESSION_HEADER = {"X-Session-ID": "e" * 32}


@pytest.fixture()
def profiles_dir(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_diff_api_")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", d)
    from app.core import test_profile

    monkeypatch.setattr(test_profile, "PROFILES_DIR", d)
    with open(os.path.join(d, "defaults.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump({"name": "defaults", "oracles": {"duration": {"min_seconds": 60}}}, f)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def client(tmp_path, monkeypatch, profiles_dir):
    from app.api import routes
    from app.core.config_store import ConfigStore

    from app.core import creator_store

    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(routes, "_global_config_store", ConfigStore(base_dir=str(tmp_path / "cfg")))
    from app.main import app

    return TestClient(app)


class TestDiffFieldsEndpoint:
    def test_lists_fields(self, client):
        resp = client.get("/api/profiles/diff-fields", headers=SESSION_HEADER)
        assert resp.status_code == 200, resp.text
        fields = resp.json()["fields"]
        keys = {f["key"] for f in fields}
        assert "oracles.duration.min_seconds" in keys
        assert "criterion_mapping.log_keyword_present.threshold" in keys

    def test_no_session_header_rejected(self, client):
        # 中间件默认要求会话头；确认这个接口也在保护范围内（缺头时 400）
        assert client.get("/api/profiles/diff-fields").status_code == 400


class TestResolveConsumption:
    """合并预览要说明哪些键真正进执行链路，避免改了没效果。"""

    def test_defaults_only_has_consumption(self, client):
        resp = client.get("/api/profiles/resolve", headers=SESSION_HEADER)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert "consumption" in body
        assert "keys" in body
        consumption = body["consumption"]
        assert consumption["total"] >= 1
        assert consumption["total"] == consumption["applied"] + consumption["not_applied"]
        # 默认层里仍有不生效的键，必须被标出来
        assert consumption["not_applied"] >= 1
        assert consumption["groups"]

    def test_keys_table_explains_oracle_gate(self, client):
        body = client.get("/api/profiles/resolve", headers=SESSION_HEADER).json()
        key = "oracles.duration.min_seconds"
        assert key in body["keys"]
        # oracles 已接入，但只在 oracle_gate=on 时生效
        assert body["keys"][key]["applied"] is True
        assert "oracle_gate" in body["keys"][key]["hint"]

    def test_threshold_marked_applied(self, client, profiles_dir):
        os.makedirs(os.path.join(profiles_dir, "projects"), exist_ok=True)
        with open(os.path.join(profiles_dir, "projects", "p.yaml"), "w", encoding="utf-8") as f:
            yaml.safe_dump(
                {"name": "p",
                 "criterion_mapping": {"log_keyword_present": {"threshold": 0.7}}}, f)
        from app.core import creator_store

        proj = creator_store.create_project("p", "test")
        proj.setdefault("test", {})["profile"] = "projects/p.yaml"
        creator_store.save_project(proj)
        body = client.get(
            "/api/profiles/resolve", headers=SESSION_HEADER,
            params={"project_id": proj["project_id"]}).json()
        assert body["keys"]["criterion_mapping.log_keyword_present.threshold"]["applied"] is True


class TestDiffDraftEndpoint:
    def test_saves_project_draft(self, client, profiles_dir):
        resp = client.post("/api/profiles/diff-draft", headers=SESSION_HEADER, json={
            "answers": {"oracles.duration.min_seconds": 28800,
                        "criterion_mapping.log_keyword_present.threshold": 70},
            "name": "chery-x",
        })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["draft"]["path"].startswith("_drafts/projects/")
        saved = yaml.safe_load(open(os.path.join(profiles_dir, body["draft"]["path"]),
                                    encoding="utf-8"))
        assert saved["inherit"] == "defaults"
        assert saved["oracles"]["duration"]["min_seconds"] == 28800
        assert saved["criterion_mapping"]["log_keyword_present"]["threshold"] == pytest.approx(0.7)

    def test_save_false_writes_nothing(self, client, profiles_dir):
        resp = client.post("/api/profiles/diff-draft", headers=SESSION_HEADER, json={
            "answers": {"oracles.loop.min_rounds": 5}, "save": False})
        assert resp.status_code == 200
        assert "draft" not in resp.json()
        assert not os.path.isdir(os.path.join(profiles_dir, "_drafts"))

    def test_invalid_answer_reported_not_fatal(self, client):
        resp = client.post("/api/profiles/diff-draft", headers=SESSION_HEADER, json={
            "answers": {"oracles.duration.min_seconds": 120,
                        "criterion_mapping.log_keyword_present.threshold": 200,
                        "bogus.key": 1},
            "save": False})
        body = resp.json()
        codes = {i["code"] for i in body["issues"]}
        assert "out_of_range" in codes
        assert "unknown_key" in codes
        assert body["overrides"]["oracles"]["duration"]["min_seconds"] == 120


class TestExportEndpoint:
    def test_exports_defaults_without_other_layers(self, client, profiles_dir):
        resp = client.get("/api/profiles/export", headers=SESSION_HEADER)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["layers"] == ["defaults.yaml"]
        assert "inherit" not in body["profile"]
        assert body["profile"]["oracles"]["duration"]["min_seconds"] == 60

    def test_exports_merged_project(self, client, profiles_dir):
        with open(os.path.join(profiles_dir, "defaults.yaml"), "w", encoding="utf-8") as f:
            yaml.safe_dump({"name": "defaults", "oracles": {"duration": {"min_seconds": 60}}}, f)
        os.makedirs(os.path.join(profiles_dir, "projects"), exist_ok=True)
        with open(os.path.join(profiles_dir, "projects", "p.yaml"), "w", encoding="utf-8") as f:
            yaml.safe_dump({"inherit": "defaults", "name": "p",
                            "oracles": {"duration": {"min_seconds": 3600}}}, f)

        from app.core import creator_store

        project = creator_store.create_project("导出项目", project_type="test")
        project.setdefault("test", {})["profile"] = "projects/p.yaml"
        creator_store.save_project(project)

        resp = client.get(f"/api/profiles/export?project_id={project['project_id']}",
                          headers=SESSION_HEADER)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["profile"]["oracles"]["duration"]["min_seconds"] == 3600
        assert body["profile"]["name"] == "p"

    def test_write_draft(self, client, profiles_dir):
        resp = client.get("/api/profiles/export?write_draft=true", headers=SESSION_HEADER)
        body = resp.json()
        assert body["draft"]["path"].startswith("_drafts/projects/")
        assert os.path.isfile(os.path.join(profiles_dir, body["draft"]["path"]))


class TestSkillImportEndpoint:
    def _make_pkg(self, tmp_path):
        pkg = tmp_path / "skill-demo"
        pkg.mkdir()
        (pkg / "skill.yaml").write_text(
            "name: demo\nboard: board.yaml\ncriteria: c.yaml\n", encoding="utf-8")
        (pkg / "board.yaml").write_text(
            "board:\n  host: 10.1.1.1\nusable_mask_positions: [0]\nmask_positions: {'0': 1}\n",
            encoding="utf-8")
        (pkg / "c.yaml").write_text(
            "oracles:\n  duration:\n    min_seconds: 600\n", encoding="utf-8")
        return pkg

    def test_imports_project_draft(self, client, profiles_dir, tmp_path):
        pkg = self._make_pkg(tmp_path)
        resp = client.post("/api/profiles/import-project-skill", headers=SESSION_HEADER,
                           json={"path": str(pkg)})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["draft"]["path"].startswith("_drafts/projects/")
        saved = yaml.safe_load(open(os.path.join(profiles_dir, body["draft"]["path"]),
                                    encoding="utf-8"))
        assert saved["oracles"]["duration"]["min_seconds"] == 600
        assert saved["board"]["board"]["host"] == "10.1.1.1"
        assert body["pending_fields"] == []

    def test_missing_pkg_returns_400(self, client, tmp_path):
        resp = client.post("/api/profiles/import-project-skill", headers=SESSION_HEADER,
                           json={"path": str(tmp_path / "nope")})
        assert resp.status_code == 400

    def test_board_draft_optional(self, client, profiles_dir, tmp_path):
        pkg = self._make_pkg(tmp_path)
        resp = client.post("/api/profiles/import-project-skill", headers=SESSION_HEADER,
                           json={"path": str(pkg), "write_board": True})
        assert resp.json()["board_draft"]["path"].startswith("_drafts/boards/")
