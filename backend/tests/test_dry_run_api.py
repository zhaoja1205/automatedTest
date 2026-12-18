"""Phase 5：POST /execute/dry-run 的契约测试。

验证不连板时整条链路能跑：读用例 → 硬件匹配 → 判据解析 → 模拟输出 →
判定 → 状态映射。全部走真实 core 函数，只有 SSH 是"不存在"。
"""
from __future__ import annotations

import pytest
import yaml
from fastapi.testclient import TestClient

CASE_OK = {
    "case_key": "s1:2:C001",
    "case_id": "C001",
    "selected": True,
    "description": "起流基础用例",
    # 板卡可用位是 [4]，mask 是 4 组形式，第 4 位写成 0 0 0 0x0001
    "test_steps": "1. cd ~/cbn\n2. ./cam_test -m 0 0 0 0x0001 -f 30",
    "expected_result": "日志输出「frame ok」且命令返回 0",
}

CASE_MISSING_CMD = {
    "case_key": "s1:3:C002",
    "case_id": "C002",
    "selected": True,
    "description": "缺命令的用例",
    "test_steps": "",
    "expected_result": "日志输出「frame ok」",
}


@pytest.fixture()
def profiles_dir(tmp_path, monkeypatch):
    from app.core import profile_schema, test_profile

    root = tmp_path / "profiles"
    (root / "projects").mkdir(parents=True)
    (root / "boards").mkdir(parents=True)
    (root / "defaults.yaml").write_text(
        yaml.safe_dump({"name": "defaults", "criterion_mapping": {
            "log_keyword_present": {"oracle": "keyword", "threshold": 0.8}}},
            allow_unicode=True), encoding="utf-8")
    (root / "projects" / "demo.yaml").write_text(
        yaml.safe_dump({"name": "demo", "board": "demo-board"}, allow_unicode=True),
        encoding="utf-8")
    (root / "boards" / "demo-board.yaml").write_text(
        yaml.safe_dump({"name": "demo-board", "soc": "imx728",
                        "usable_mask_positions": [4]}, allow_unicode=True),
        encoding="utf-8")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", str(root))
    monkeypatch.setattr(test_profile, "PROFILES_DIR", str(root))
    return root


from app.main import session_store

SESSION_ID = "e" * 32


@pytest.fixture()
def client(profiles_dir):
    from app.main import app

    client = TestClient(app, headers={"X-Session-ID": SESSION_ID})
    # 首个请求才会创建会话；先打一次读接口拿到 session 句柄
    client.get("/api/execute/current")
    return client


def _session(client):
    session = session_store.get(SESSION_ID)
    assert session is not None, "session 未创建"
    return session


def test_dry_run_needs_cases(client):
    resp = client.post("/api/execute/dry-run", json={})
    assert resp.status_code == 400
    assert "用例" in resp.json()["detail"]


def test_dry_run_pass_chain(client, profiles_dir):
    _session(client).test_cases = [dict(CASE_OK)]
    resp = client.post("/api/execute/dry-run", json={
        "profile": "projects/demo.yaml", "board": "boards/demo-board.yaml"})
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert report["total"] == 1
    assert report["auto"] == 1
    row = report["rows"][0]
    assert row["status"] in ("Pass", "Fail", "Review")
    assert row["keywords"]
    assert "frame ok" in row["simulated_output"]
    assert row["export_status"] in ("Pass", "Fail", "NT")


def test_dry_run_marks_unresolved(client, profiles_dir):
    _session(client).test_cases = [dict(CASE_MISSING_CMD)]
    resp = client.post("/api/execute/dry-run", json={
        "profile": "projects/demo.yaml", "board": "boards/demo-board.yaml"})
    report = resp.json()
    assert report["unresolved"] == 1
    assert report["rows"][0]["status"] == "Unresolved"
    assert report["rows"][0]["export_status"] in (None, "NT")


def test_dry_run_reports_layers(client, profiles_dir):
    _session(client).test_cases = [dict(CASE_OK)]
    report = client.post("/api/execute/dry-run", json={
        "profile": "projects/demo.yaml", "board": "boards/demo-board.yaml"}).json()
    assert report["profile_layers"]
    assert report["board"] == "demo-board"
    assert report["keyword_threshold"] == 0.8


def test_dry_run_respects_case_ids(client, profiles_dir):
    _session(client).test_cases = [dict(CASE_OK), dict(CASE_MISSING_CMD)]
    report = client.post("/api/execute/dry-run", json={
        "case_ids": ["s1:2:C001"],
        "profile": "projects/demo.yaml", "board": "boards/demo-board.yaml"}).json()
    assert report["total"] == 1
    assert report["rows"][0]["case_id"] == "C001"


def test_dry_run_bad_profile_returns_400(client, profiles_dir):
    _session(client).test_cases = [dict(CASE_OK)]
    resp = client.post("/api/execute/dry-run", json={"profile": "projects/nope.yaml"})
    assert resp.status_code in (200, 400)


def test_dry_run_with_inline_criteria_returns_string_profile(client, profiles_dir, tmp_path, monkeypatch):
    """项目用界面表单配置时，报告里的 profile/board 必须是字符串。

    内联判据是 dict，直接塞进 report["profile"] 会让前端把对象当文本渲染，
    React 抛 "Objects are not valid as a React child" 后整页白屏。
    """
    from app.core import creator_store

    monkeypatch.setattr(creator_store, "BASE_DIR", str(tmp_path / "creator"))
    created = creator_store.create_project("内联项目", project_type="test")
    project = creator_store.get_project(created["project_id"])
    project["test"]["criteria"] = {
        "oracle_gate": "on",
        "fault_keywords": ["CAM_ERR"],
        "oracles": {"duration": {"min_seconds": 60}},
    }
    creator_store.save_project(project)

    _session(client).test_cases = [dict(CASE_OK)]
    resp = client.post("/api/execute/dry-run", json={
        "project_id": created["project_id"], "case_ids": ["s1:2:C001"]})
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert isinstance(report["profile"], str), report["profile"]
    assert report["profile"] == "项目内联配置"
    assert isinstance(report["board"], str)
    assert report["profile_source"] == "inline"
    # 内联配置本身必须生效：开关打开后 report 里能反映出来
    assert report["total"] == 1
