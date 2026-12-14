"""test_runs.case_version：建表有列、旧库幂等迁移、写入与按版本查询。"""
import sqlite3

import pytest

from app.core.history_store import HistoryStore


@pytest.fixture()
def store(tmp_path):
    return HistoryStore(str(tmp_path / "history.db"))


def _run(run_id: str, case_version: str = "", project_id: str = "") -> dict:
    return {
        "run_id": run_id,
        "session_id": "a" * 32,
        "project_id": project_id,
        "case_version": case_version,
        "status": "finished",
        "started_at": "2026-01-01T00:00:00",
        "total_count": 1,
        "pass_count": 1,
    }


def test_schema_has_case_version_column(store):
    with store._get_conn() as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(test_runs)")}
    assert "case_version" in cols


def test_save_run_roundtrip_case_version(store):
    store.save_run(_run("r1", case_version="v2", project_id="p1"), [])
    run = store.get_run("r1")
    assert run["case_version"] == "v2"

    runs, total = store.list_runs(project_id="p1")
    assert total == 1
    assert runs[0]["case_version"] == "v2"


def test_save_run_without_case_version_defaults_empty(store):
    store.save_run(_run("r2", project_id="p1"), [])
    assert store.get_run("r2")["case_version"] == ""


def test_list_runs_filter_by_case_version(store):
    store.save_run(_run("a", case_version="v1", project_id="p1"), [])
    store.save_run(_run("b", case_version="v2", project_id="p1"), [])
    store.save_run(_run("c", case_version="v2", project_id="p1"), [])

    runs, total = store.list_runs(project_id="p1", case_version="v2")
    assert total == 2
    assert {r["run_id"] for r in runs} == {"b", "c"}

    runs, total = store.list_runs(project_id="p1")
    assert total == 3


def test_legacy_db_migrated_idempotently(tmp_path):
    """旧库缺 project_id / case_version 两列时，初始化自动补列且可重复执行。"""
    db_path = str(tmp_path / "legacy.db")
    store = HistoryStore(db_path)
    with store._get_conn() as c:
        c.execute("DROP INDEX IF EXISTS idx_test_runs_started")
        c.execute("ALTER TABLE test_runs DROP COLUMN project_id")
        c.execute("ALTER TABLE test_runs DROP COLUMN case_version")
        c.commit()
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO test_runs (run_id, session_id, started_at) VALUES ('old', 's1', '2026-01-01T00:00:00')"
    )
    conn.commit()
    conn.close()

    store = HistoryStore(db_path)
    # 重建一次，确认迁移幂等（列已存在时不报错）
    HistoryStore(db_path)

    with store._get_conn() as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(test_runs)")}
    assert {"project_id", "case_version"} <= cols

    old = store.get_run("old")
    assert old["case_version"] == ""
    assert old["project_id"] == ""

    store.save_run(_run("new", case_version="v3", project_id="p1"), [])
    runs, total = store.list_runs(project_id="p1", case_version="v3")
    assert total == 1 and runs[0]["run_id"] == "new"
