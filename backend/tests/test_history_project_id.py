"""测试侧项目外壳（P2）：执行记录归属项目。

需求：
- history.db 的 test_runs 增加 project_id 列，旧库能平滑加列（幂等）；
- save_run 写入 project_id；
- list_runs 支持按 project_id 过滤，不带 project_id 时行为与旧版一致；
- 旧记录（project_id 为空）在不过滤时仍然可见。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile

import pytest

from app.core.history_store import HistoryStore


@pytest.fixture()
def store():
    d = tempfile.mkdtemp(prefix="history_test_")
    db_path = os.path.join(d, "history.db")
    s = HistoryStore(db_path=db_path)
    yield s
    shutil.rmtree(d, ignore_errors=True)


def _run(run_id: str, project_id: str = "") -> dict:
    row = {
        "run_id": run_id,
        "session_id": "s" * 32,
        "status": "finished",
        "started_at": "2026-01-01 00:00:00",
        "ended_at": "2026-01-01 00:01:00",
        "duration_seconds": 60,
        "excel_filename": "cases.xlsx",
        "excel_path": "",
        "sheets_used": "",
        "tester_name": "",
        "test_version": "",
        "total_count": 1,
        "pass_count": 1,
        "fail_count": 0,
        "block_count": 0,
        "na_count": 0,
        "nt_count": 0,
        "review_count": 0,
        "pass_rate": 1.0,
        "project_id": project_id,
    }
    return row


def test_schema_has_project_id(store):
    conn = sqlite3.connect(store.db_path)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(test_runs)").fetchall()]
    finally:
        conn.close()
    assert "project_id" in cols


def test_migration_is_idempotent():
    """重新打开同一个库不会因为重复 ADD COLUMN 而报错。"""
    d = tempfile.mkdtemp(prefix="history_mig_")
    db_path = os.path.join(d, "history.db")
    try:
        HistoryStore(db_path=db_path)
        # 第二次构造 → 走迁移检查，不能抛异常
        s2 = HistoryStore(db_path=db_path)
        conn = sqlite3.connect(s2.db_path)
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(test_runs)").fetchall()]
        finally:
            conn.close()
        assert cols.count("project_id") == 1
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_save_and_filter_by_project(store):
    store.save_run(_run("r1", "projA"), [])
    store.save_run(_run("r2", "projA"), [])
    store.save_run(_run("r3", "projB"), [])
    store.save_run(_run("r4", ""), [])  # 无项目归属（旧行为）

    runs_a, total_a = store.list_runs(project_id="projA")
    assert total_a == 2
    assert sorted(r["run_id"] for r in runs_a) == ["r1", "r2"]

    runs_b, total_b = store.list_runs(project_id="projB")
    assert total_b == 1
    assert runs_b[0]["run_id"] == "r3"

    # 不带 project_id → 全部可见（含空归属的旧记录）
    all_runs, total_all = store.list_runs()
    assert total_all == 4
    assert "r4" in [r["run_id"] for r in all_runs]


def test_saved_project_id_roundtrip(store):
    store.save_run(_run("r1", "projA"), [])
    got = store.get_run("r1")
    assert got is not None
    assert got["project_id"] == "projA"
