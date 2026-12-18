"""Phase 3.6：阈值调优建议接口。

POST /api/profiles/tune — 从历史执行记录筛环境噪音 Fail，给 threshold/tolerance 建议。
测试里用临时 history.db，AI 走"未启用"回退路径。
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core import creator_store, history_store, profile_schema

SESSION_HEADER = {"X-Session-ID": "d" * 32}

RUN = {
    "run_id": "run-1", "session_id": "s" * 32, "project_id": "p1",
    "case_version": "v1", "status": "finished",
    "started_at": "2026-12-01T10:00:00", "ended_at": "2026-12-01T10:10:00",
    "duration_seconds": 600, "excel_filename": "cases.xlsx",
    "excel_path": "/tmp/cases.xlsx", "sheets_used": "Sheet1",
    "tester_name": "t", "test_version": "v1", "total_count": 3,
    "pass_count": 1, "fail_count": 2, "block_count": 0, "na_count": 0,
    "nt_count": 0, "review_count": 0, "pass_rate": 33.3,
}

RESULTS = [
    {"run_id": "run-1", "case_id": "C1", "status": "Fail", "expected_result": "日志中出现 ABC 关键字",
     "actual_result": "命令执行超时 (timeout)", "match_reason": ""},
    {"run_id": "run-1", "case_id": "C2", "status": "Fail", "expected_result": "帧率达到 30fps",
     "actual_result": "Connection refused", "match_reason": ""},
    {"run_id": "run-1", "case_id": "C3", "status": "Pass", "expected_result": "日志中出现 XYZ",
     "actual_result": "ok", "match_reason": ""},
]


@pytest.fixture()
def profiles_dir(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_tune_api_")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", d)
    from app.core import test_profile

    monkeypatch.setattr(test_profile, "PROFILES_DIR", d)
    with open(os.path.join(d, "defaults.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump({
            "name": "defaults",
            "criterion_mapping": {
                "log_keyword_present": {"oracle": "keyword", "threshold": 0.8},
                "numeric_fps": {"oracle": "numeric", "tolerance": 0.2},
            },
        }, f, allow_unicode=True)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture()
def store(tmp_path, monkeypatch):
    s = history_store.HistoryStore(str(tmp_path / "history.db"))
    monkeypatch.setattr(history_store, "_instance", s)
    s.save_run(RUN, RESULTS)
    return s


@pytest.fixture()
def client(tmp_path, monkeypatch, profiles_dir, store):
    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path))
    # 隔离全局 AI 配置：工作区的 runtime/ai_config.json 可能已启用真实 LLM，
    # 不隔离的话测试会真的发起对外请求
    from app.api import routes
    from app.core.config_store import ConfigStore

    monkeypatch.setattr(routes, "_global_config_store", ConfigStore(base_dir=str(tmp_path / "cfg")))
    from app.main import app

    return TestClient(app)


class TestTuneEndpoint:
    def test_heuristic_without_ai(self, client, profiles_dir, store):
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": False})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["source"] == "heuristic"
        assert body["sample_count"] == 2
        assert body["result_count"] == 3
        crits = {s["criterion"] for s in body["suggestions"]}
        assert "log_keyword_present" in crits
        assert "numeric_fps" in crits

    def test_ai_disabled_falls_back(self, client, profiles_dir, store):
        # 默认 AI 未启用 → 仍然返回统计结论，不报错
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER, json={})
        assert resp.status_code == 200
        assert resp.json()["source"] == "heuristic"

    def test_writes_draft_to_projects(self, client, profiles_dir, store):
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": False, "name": "tune-x"})
        body = resp.json()
        assert body["draft"]["path"].startswith("_drafts/projects/")
        saved = yaml.safe_load(open(os.path.join(profiles_dir, body["draft"]["path"]),
                                    encoding="utf-8"))
        assert saved["threshold_suggestions"]
        assert "criterion_mapping" in saved

    def test_save_false_writes_nothing(self, client, profiles_dir, store):
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": False, "save": False})
        assert resp.status_code == 200
        assert "draft" not in resp.json()
        assert not os.path.isdir(os.path.join(profiles_dir, "_drafts"))

    def test_explicit_run_ids(self, client, profiles_dir, store):
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": False, "run_ids": ["run-1"], "save": False})
        assert resp.json()["run_ids"] == ["run-1"]

    def test_unknown_run_yields_no_samples(self, client, profiles_dir, store):
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": False, "run_ids": ["nope"], "save": False})
        body = resp.json()
        assert body["sample_count"] == 0
        assert body["suggestions"] == []

    def test_custom_mapping(self, client, profiles_dir, store):
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": False, "save": False,
                                 "criterion_mapping": {
                                     "log_keyword_present": {"oracle": "keyword", "threshold": 1.0}}})
        body = resp.json()
        tip = next(s for s in body["suggestions"] if s["criterion"] == "log_keyword_present")
        assert tip["current"] == 1.0
        assert tip["proposed"] < 1.0

    def test_requires_session_header(self, client, profiles_dir):
        resp = client.post("/api/profiles/tune", json={"use_ai": False})
        assert resp.status_code in (400, 401, 403, 422)

    def test_ai_exception_is_swallowed(self, client, profiles_dir, store, monkeypatch):
        class Boom:
            async def suggest_threshold_tuning(self, *a, **k):
                raise RuntimeError("provider down")

        from app.api import routes

        monkeypatch.setattr(routes, "_get_ai_service", lambda session: Boom())
        resp = client.post("/api/profiles/tune", headers=SESSION_HEADER,
                           json={"use_ai": True, "save": False})
        assert resp.status_code == 200
        assert resp.json()["source"] == "heuristic"
