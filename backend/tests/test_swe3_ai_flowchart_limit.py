"""SWE.3 单函数 AI 流程图：阈值 0 表示不限行数，body_lines > 0 不应被 skipped_complex。"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return TestClient(app, headers={"X-Session-ID": uuid.uuid4().hex})


def _create_project_with_scan(client):
    r = client.post("/api/aspice/projects", json={"name": "flow-limit"})
    assert r.status_code == 200, r.text
    pid = r.json()["project_id"]
    from app.core import engineering_store
    scan = {
        "files": [{
            "path": "src/foo.cpp",
            "classes": [{
                "name": "Foo",
                "functions": [{
                    "key": "foo_key",
                    "name": "Foo::bar",
                    "body_lines": 67,
                    "is_sdk": False,
                    "diff_status": "modified",
                }],
            }],
        }],
        "stats": {"total_functions": 1},
    }
    engineering_store.write_scan_cache(pid, "A001", scan)
    return pid


def test_augment_one_retry_does_not_skip_nonempty_body(client, monkeypatch):
    from app.core.swe3_ai import Swe3AI

    calls = {"flow": 0}

    async def fake_intro(self, fn):
        return "函数介绍"

    async def fake_flow(self, fn, max_retries=3):
        calls["flow"] += 1
        return {"status": "ok", "plantuml": "@startuml\nA -> B\n@enduml",
                "retries": 0, "last_error": ""}

    monkeypatch.setattr(Swe3AI, "generate_function_intro", fake_intro)
    monkeypatch.setattr(Swe3AI, "generate_function_flowchart_with_retry", fake_flow)

    pid = _create_project_with_scan(client)
    r = client.post(
        f"/api/aspice/projects/{pid}/swe3/ai/augment-one-retry",
        json={"component_id": "A001", "key": "foo_key", "max_retries": 3},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ai_status"] == "ok"
    assert data["ai_flowchart"].startswith("@startuml")
    assert calls["flow"] == 1


def test_augment_one_retry_still_skips_when_limit_positive(client, monkeypatch):
    from app.api import aspice_routes
    from app.core.swe3_ai import Swe3AI

    async def fake_intro(self, fn):
        return ""

    async def fake_flow(self, fn, max_retries=3):
        raise AssertionError("超过正阈值时不应调用 AI")

    monkeypatch.setattr(Swe3AI, "generate_function_intro", fake_intro)
    monkeypatch.setattr(Swe3AI, "generate_function_flowchart_with_retry", fake_flow)
    monkeypatch.setattr(aspice_routes, "_AUTO_AUGMENT_FLOW_BODY_LIMIT", 30)

    pid = _create_project_with_scan(client)
    r = client.post(
        f"/api/aspice/projects/{pid}/swe3/ai/augment-one-retry",
        json={"component_id": "A001", "key": "foo_key", "max_retries": 3},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ai_status"] == "skipped_complex"
    assert "67" in data["ai_last_error"]
