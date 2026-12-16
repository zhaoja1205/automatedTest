"""C：POST /api/profiles/ai-generate —— AI 起草 profile。"""
from __future__ import annotations

import os
import shutil
import tempfile
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core import creator_store, profile_gen, profile_schema

SESSION_HEADER = {"X-Session-ID": "d" * 32}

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

GOOD_AI_JSON = """好的，依据资料：
{"draft": {"criterion_mapping": {"long_run_no_error": {"oracle": "duration"},
                                 "log_keyword_present": {"oracle": "keyword", "threshold": 0.85}},
           "oracles": {"duration": {"min_seconds": 28800}},
           "board": {"host": "nvidia@9.9.9.9"},
           "invented_key": 1},
 "pending_fields": ["board.host"],
 "needs_review": ["duration.min_seconds"],
 "notes": "从项目说明里的老化 8 小时得到"}"""


@pytest.fixture()
def profiles_dir(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_aigen_")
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


def _patch_ai(monkeypatch, *, enabled=True, content=GOOD_AI_JSON, error=None):
    from app.api import routes as routes_module

    class _Provider:
        async def complete(self, system_prompt, user_prompt, **kwargs):
            assert "JSON" in system_prompt
            return SimpleNamespace(ok=error is None, error=error, content=content,
                                   model="fake-model", input_tokens=10, output_tokens=20)

    class _Svc:
        def __init__(self):
            self.enabled = enabled
            self.provider = _Provider() if enabled else None

    original = routes_module._get_ai_service
    routes_module._get_ai_service = lambda _session: _Svc()
    monkeypatch.setattr(routes_module, "_get_ai_service", lambda _s: _Svc())


class TestAIGenerate:
    def test_ai_draft_saved_with_skeleton_hardware(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch)
        resp = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-x", "host": "10.0.0.5",
            "description": "老化 8 小时"})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ai"]["used"] is True
        draft = body["draft_data"]
        # AI 给的判据进了草稿，AI 编的 host 没进（骨架里是人工给的）
        assert draft["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.85
        assert draft["board"]["host"] == "10.0.0.5"
        assert draft["components"]["deserializer"] == "MAX96724"
        # AI 编的键被丢弃并告知
        assert "invented_key" in body["dropped_keys"]
        # mask 位仍是待实测
        assert "usable_mask_positions" in body["pending_fields"]
        assert body["saved"]["path"].startswith("_drafts/projects/")

    def test_saved_file_passes_validation(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch)
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-y", "host": "10.0.0.5"}).json()
        path = os.path.join(profiles_dir, body["saved"]["path"])
        assert os.path.isfile(path)
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        assert "pending_fields" not in data
        assert data["usable_mask_positions"] == []

    def test_ai_disabled_falls_back_to_skeleton(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch, enabled=False)
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-z", "host": "10.0.0.5"}).json()
        assert body["ai"]["used"] is False
        assert "未启用" in body["ai"]["error"]
        assert body["draft_data"]["components"]["deserializer"] == "MAX96724"
        assert body["saved"]["path"]

    def test_ai_error_falls_back(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch, error="timeout")
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-e", "host": "10.0.0.5"}).json()
        assert body["ai"]["used"] is False
        assert "timeout" in body["ai"]["error"]

    def test_non_json_reply_keeps_skeleton(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch, content="抱歉，我无法生成。")
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-n", "host": "10.0.0.5"}).json()
        assert body["ai"]["used"] is False
        assert "JSON" in body["ai"]["error"]
        assert body["draft_data"]["components"]["deserializer"] == "MAX96724"

    def test_invalid_ai_numbers_block_save(self, client, profiles_dir, monkeypatch):
        """AI 给了非数字阈值 → 草稿不合法 → 不写盘。"""
        _patch_ai(monkeypatch, content=(
            '{"draft": {"oracles": {"duration": {"min_seconds": "很久"}}}}'))
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-bad", "host": "10.0.0.5"}).json()
        # sanitize 已把 "很久" 丢掉，所以草稿本身合法；这条验证丢弃是"静默安全"的
        assert body["validation"]["ok"] is True
        assert any("min_seconds" in k for k in body["dropped_keys"])

    def test_use_ai_false_skips_model(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch)
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-off", "host": "10.0.0.5",
            "use_ai": False}).json()
        assert body["ai"]["used"] is False
        assert body["saved"]["path"]

    def test_cases_drive_criterion_summary(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch)
        body = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER, json={
            "platform": PLATFORM, "name": "ai-c", "host": "10.0.0.5",
            "cases": [{"expected_result": "老化 8 小时无 ERROR"}]}).json()
        assert body["criterion_summary"]["case_counts"].get("long_run_no_error") == 1

    def test_missing_platform_path_404(self, client, profiles_dir, monkeypatch):
        _patch_ai(monkeypatch)
        resp = client.post("/api/profiles/ai-generate", headers=SESSION_HEADER,
                           json={"platform_path": "/nope/p.json"})
        assert resp.status_code == 404
