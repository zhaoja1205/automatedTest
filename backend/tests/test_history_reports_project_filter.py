"""报告列表按项目过滤（P1 1-7）。

- HistoryStore.list_reports 支持 project_id 过滤（按 test_reports.run_id 归属的 test_runs.project_id）
- 不带 project_id 时行为与旧版一致（全部报告）
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest

from app.core.history_store import HistoryStore


@pytest.fixture()
def store():
    d = tempfile.mkdtemp(prefix="history_reports_test_")
    db_path = os.path.join(d, "history.db")
    s = HistoryStore(db_path=db_path)
    yield s
    shutil.rmtree(d, ignore_errors=True)


def _run(run_id: str, project_id: str = "") -> dict:
    return {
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


def _report(report_id: str, run_id: str) -> dict:
    return {
        "report_id": report_id,
        "run_id": run_id,
        "title": f"report {report_id}",
        "report_type": "summary",
        "format": "html",
        "content": "{}",
        "total_count": 1,
        "pass_count": 1,
        "fail_count": 0,
        "pass_rate": 1.0,
        "tester_name": "",
        "test_version": "",
    }


def test_list_reports_filters_by_project(store):
    store.save_run(_run("r1", "projA"), [])
    store.save_run(_run("r2", "projA"), [])
    store.save_run(_run("r3", "projB"), [])
    store.save_report(_report("rep1", "r1"))
    store.save_report(_report("rep2", "r2"))
    store.save_report(_report("rep3", "r3"))

    reports_a, total_a = store.list_reports(project_id="projA")
    assert total_a == 2
    assert sorted(r["report_id"] for r in reports_a) == ["rep1", "rep2"]

    reports_b, total_b = store.list_reports(project_id="projB")
    assert total_b == 1
    assert reports_b[0]["report_id"] == "rep3"

    # 空 project_id → 全部可见（旧行为）
    all_reports, total_all = store.list_reports()
    assert total_all == 3
    assert {r["report_id"] for r in all_reports} == {"rep1", "rep2", "rep3"}


def test_list_reports_project_filter_pagination(store):
    for i in range(3):
        rid = f"r{i}"
        store.save_run(_run(rid, "projA"), [])
        store.save_report(_report(f"rep{i}", rid))
    store.save_run(_run("r9", "projB"), [])
    store.save_report(_report("rep9", "r9"))

    page, total = store.list_reports(limit=2, offset=0, project_id="projA")
    assert total == 3
    assert len(page) == 2
    page2, total2 = store.list_reports(limit=2, offset=2, project_id="projA")
    assert total2 == 3
    assert len(page2) == 1
    assert page2[0]["report_id"] not in {r["report_id"] for r in page}
