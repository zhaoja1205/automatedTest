"""执行日志（非板端原始输出）落盘与历史检索单测。"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND_DIR)

from types import SimpleNamespace

from app.core.execution_log import (  # noqa: E402
    ARCHIVE_EXECUTION_SUBDIR,
    ExecutionLogRecorder,
    archive_execution_log_dir,
    delete_execution_log,
    execution_log_roots,
    find_execution_log,
    list_execution_logs,
    read_execution_log,
)

RUN_ID = "a" * 32
RUN_ID_2 = "b" * 32


def test_recorder_writes_entries_and_metadata(tmp_path):
    recorder = ExecutionLogRecorder(
        RUN_ID,
        session_id="session-1",
        metadata={
            "started_at": "2026-11-19T10:00:00",
            "excel_filename": "case.xlsx",
            "tester_name": "tester",
            "test_version": "1.0",
        },
        root_dir=str(tmp_path),
    )
    recorder.append("SSH 连接成功", "info", timestamp_ms=1_700_000_000_000)
    recorder.append("执行异常", "error", timestamp_ms=1_700_000_001_000)

    meta_path = recorder.meta_path
    assert os.path.isfile(meta_path)
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["run_id"] == RUN_ID
    assert meta["session_id"] == "session-1"
    assert meta["status"] == "running"
    assert meta["excel_filename"] == "case.xlsx"

    recorder.close(status="finished", message="执行完成")
    content = read_execution_log(recorder.path)
    assert "SSH 连接成功" in content
    assert "[error] 执行异常" in content
    assert "执行结束" in content
    assert "状态=finished" in content

    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["status"] == "finished"
    assert meta["ended_at"]


def test_list_find_and_delete(tmp_path):
    first = ExecutionLogRecorder(
        RUN_ID,
        metadata={"started_at": "2026-11-19T10:00:00"},
        root_dir=str(tmp_path),
    )
    first.append("第一条日志", "info")
    first.close(status="finished")

    second = ExecutionLogRecorder(
        RUN_ID_2,
        metadata={"started_at": "2026-11-19T11:00:00"},
        root_dir=str(tmp_path),
    )
    second.append("第二条日志", "warning")
    second.close(status="stopped")

    items = list_execution_logs(root_dir=str(tmp_path))
    assert [item["run_id"] for item in items] == [RUN_ID_2, RUN_ID]
    assert items[0]["status"] == "stopped"
    assert items[0]["size"] > 0

    assert find_execution_log(RUN_ID, root_dir=str(tmp_path)) == first.path
    assert find_execution_log("not-exist", root_dir=str(tmp_path)) == ""

    assert delete_execution_log(RUN_ID, root_dir=str(tmp_path)) is True
    assert not os.path.isfile(first.path)
    assert not os.path.isfile(first.meta_path)
    assert [item["run_id"] for item in list_execution_logs(root_dir=str(tmp_path))] == [RUN_ID_2]


def test_orphan_metadata_without_log_is_skipped(tmp_path):
    meta_path = tmp_path / "execution_20261119_120000_cccccccccccccccccccccccccccccccc.json"
    meta_path.write_text(
        json.dumps({"run_id": "c" * 32, "path": str(tmp_path / "missing.log")}),
        encoding="utf-8",
    )
    assert list_execution_logs(root_dir=str(tmp_path)) == []


def test_archive_execution_log_dir_follows_workspace_config(tmp_path):
    archive = tmp_path / "archive"
    workspace = SimpleNamespace(
        log_archive_enabled=True, log_archive_path=str(archive))
    target = archive_execution_log_dir(workspace)
    assert target == os.path.join(os.path.abspath(str(archive)),
                                  ARCHIVE_EXECUTION_SUBDIR)

    # 未开启 / 未配置路径 → 回退 logs/execution
    disabled = SimpleNamespace(log_archive_enabled=False,
                               log_archive_path=str(archive))
    assert archive_execution_log_dir(disabled) == os.path.join("logs", "execution")
    empty = SimpleNamespace(log_archive_enabled=True, log_archive_path="")
    assert archive_execution_log_dir(empty) == os.path.join("logs", "execution")
    assert archive_execution_log_dir(None) == os.path.join("logs", "execution")


def test_execution_log_roots_and_listing_merge_archive_and_default(tmp_path):
    archive = tmp_path / "archive"
    workspace = SimpleNamespace(
        log_archive_enabled=True, log_archive_path=str(archive))
    archive_dir = archive_execution_log_dir(workspace)

    # 归档目录写一条新日志，旧 logs/execution 里有一条历史日志
    new_rec = ExecutionLogRecorder(
        RUN_ID, metadata={"started_at": "2026-12-28T10:00:00"},
        root_dir=archive_dir,
    )
    new_rec.append("归档过程日志", "info")
    new_rec.close(status="finished")
    legacy_dir = str(tmp_path / "legacy_execution")
    old_rec = ExecutionLogRecorder(
        RUN_ID_2, metadata={"started_at": "2026-12-20T10:00:00"},
        root_dir=legacy_dir,
    )
    old_rec.append("历史过程日志", "info")
    old_rec.close(status="finished")

    roots = execution_log_roots(workspace)
    assert os.path.abspath(archive_dir) == os.path.abspath(roots[0])
    assert any(os.path.abspath(r) == os.path.abspath(os.path.join("logs", "execution"))
               for r in roots)

    merged = list_execution_logs(
        root_dirs=[archive_dir, legacy_dir])
    assert [item["run_id"] for item in merged] == [RUN_ID, RUN_ID_2]
    assert find_execution_log(RUN_ID, root_dirs=[archive_dir, legacy_dir]) == new_rec.path
