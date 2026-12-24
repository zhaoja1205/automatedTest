"""工具优化第一批·方案一：dry-run 执行前可执行性预检。"""
from __future__ import annotations

from app.core import dry_run


# ---------- check_placeholders ----------

def test_placeholders_all_forms_detected():
    case = {
        "test_steps": "执行 /root/cam_test.sh -m {mask} ${timeout} <sensor>",
        "expected_result": "日志输出 ok",
        "prerequisites": "",
    }
    result = dry_run.check_placeholders(case, profile={})
    assert result["level"] == "blocking"
    assert set(result["unresolved"]) == {"{mask}", "${timeout}", "<sensor>"}


def test_placeholders_resolved_by_profile_params():
    case = {
        "test_steps": "执行 /root/cam_test.sh -m {mask} ${timeout}",
        "expected_result": "",
        "prerequisites": "",
    }
    profile = {"params": {"mask": "0x3", "timeout": "10"}}
    result = dry_run.check_placeholders(case, profile=profile)
    assert result["level"] == "ok"
    assert result["unresolved"] == []


def test_placeholders_empty_param_value_is_unresolved():
    case = {"test_steps": "run -m {mask}", "expected_result": "", "prerequisites": ""}
    profile = {"params": {"mask": ""}}
    result = dry_run.check_placeholders(case, profile=profile)
    assert result["level"] == "blocking"
    assert result["unresolved"] == ["{mask}"]


def test_placeholders_none_when_clean():
    case = {"test_steps": "ls /dev/video0 > /dev/null", "expected_result": "输出显示 video0"}
    result = dry_run.check_placeholders(case, profile={})
    assert result["level"] == "ok"
    assert result["unresolved"] == []


def test_placeholders_scans_expected_and_prerequisites():
    case = {
        "test_steps": "echo hi",
        "expected_result": "输出包含 {expected_word}",
        "prerequisites": "配置 <board_type> 板卡",
    }
    result = dry_run.check_placeholders(case, profile={})
    assert result["level"] == "blocking"
    assert "{expected_word}" in result["unresolved"]
    assert "<board_type>" in result["unresolved"]


# ---------- check_command ----------

def test_command_ok_for_executable_case():
    case = {
        "case_id": "C1",
        "test_steps": "1、执行命令：ls /tmp",
        "expected_result": "命令执行成功",
    }
    result = dry_run.check_command(case)
    assert result["level"] == "ok"
    assert result["command_preview"]


def test_command_missing_for_empty_steps():
    case = {"case_id": "C1", "test_steps": "", "expected_result": "x"}
    result = dry_run.check_command(case)
    assert result["level"] == "blocking"
    assert result["message"]


def test_command_missing_for_prose_only():
    case = {"case_id": "C1", "test_steps": "1、确认系统正常", "expected_result": "x"}
    result = dry_run.check_command(case)
    assert result["level"] == "blocking"


def test_command_exception_is_blocking(monkeypatch):
    from app.core import executor_adapter

    def boom(self, case, ai=None):
        raise RuntimeError("解析炸了")

    monkeypatch.setattr(executor_adapter.ExecutorAdapter, "preview_commands", boom)
    result = dry_run.check_command({"test_steps": "ls"})
    assert result["level"] == "blocking"
    assert "解析炸了" in result["message"]


# ---------- check_board_files ----------

def test_board_files_ok_when_no_paths():
    result = dry_run.check_board_files(
        {"test_steps": "1、执行命令：ls /tmp", "expected_result": "ok"}, board={})
    assert result["level"] == "ok"
    assert result["missing"] == []
    assert result["unknown"] == []


def test_board_files_unknown_without_data_source():
    case = {"test_steps": "1、执行命令：/root/internal/cam_test.sh -m 0x1", "expected_result": "ok"}
    result = dry_run.check_board_files(case, board={})
    assert result["level"] == "unknown"
    assert result["unknown"]


def test_board_files_missing_when_declared_list_does_not_contain_path():
    case = {"test_steps": "1、执行命令：/root/cam_test.sh", "expected_result": "ok"}
    board = {"board": {"files": ["/root/other.sh"]}}
    result = dry_run.check_board_files(case, board=board)
    assert result["level"] == "warning"
    assert "/root/cam_test.sh" in result["missing"]


def test_board_files_ok_when_declared_list_contains_path():
    case = {"test_steps": "1、执行命令：/root/cam_test.sh", "expected_result": "ok"}
    board = {"board": {"files": ["/root/cam_test.sh"]}}
    result = dry_run.check_board_files(case, board=board)
    assert result["level"] == "ok"


# ---------- build_contract_report 分级汇总 ----------

def _row(key, status="Pass", checks=None, blocking=False, warnings=None):
    return {
        "case_key": key, "status": status,
        "checks": checks or {}, "blocking": blocking, "warnings": warnings or [],
    }


def test_report_precheck_failed_bucket_and_counts():
    cases = [
        {"case_key": "k1", "case_id": "C1"},
        {"case_key": "k2", "case_id": "C2"},
    ]
    checks = {
        "command": {"level": "ok", "message": ""},
        "params": {"level": "blocking", "unresolved": ["{ip}"], "message": ""},
        "board_files": {"level": "ok", "missing": [], "unknown": [], "message": ""},
    }
    rows = [_row("k1"), _row("k2", checks=checks, blocking=True)]
    report = dry_run.build_contract_report(cases, rows)
    assert report["precheck_failed"] == 1
    assert report["auto"] == 1
    assert report["blocking"] == 1
    assert report["ok"] is False
    assert report["summary"]["placeholder_fail"] == 1
    assert any("阻断" in p for p in report["problems"])
    r2 = [r for r in report["rows"] if r["case_key"] == "k2"][0]
    assert r2["bucket"] == "precheck_failed"
    assert r2["blocking"] is True
    assert r2["checks"]["params"]["unresolved"] == ["{ip}"]


def test_report_old_fields_compatible_without_checks():
    cases = [{"case_key": "k1"}]
    report = dry_run.build_contract_report(cases, [{"case_key": "k1", "status": "Pass"}])
    assert report["ok"] is True
    assert report["blocking"] == 0
    assert report["warnings"] == 0
    assert report["precheck_failed"] == 0
    assert report["rows"][0]["checks"] == {}
    assert report["rows"][0]["bucket"] == "auto"


def test_report_warnings_from_board_files():
    checks = {
        "command": {"level": "ok", "message": ""},
        "params": {"level": "ok", "unresolved": [], "message": ""},
        "board_files": {"level": "warning", "missing": ["/root/a.sh"], "unknown": [], "message": ""},
    }
    cases = [{"case_key": "k1"}]
    report = dry_run.build_contract_report(
        cases, [_row("k1", checks=checks, warnings=["板端文件未确认: /root/a.sh"])])
    assert report["warnings"] == 1
    assert report["summary"]["missing_files"] == 1
    assert report["ok"] is True
    assert any("警告" in p for p in report["problems"])


def test_report_unresolved_takes_priority_over_precheck_failed():
    checks = {
        "params": {"level": "blocking", "unresolved": ["{{x}}"], "message": ""},
    }
    cases = [{"case_key": "k1"}]
    report = dry_run.build_contract_report(
        cases, [_row("k1", status="Unresolved", checks=checks, blocking=True)])
    assert report["unresolved"] == 1
    assert report["precheck_failed"] == 0
    assert report["rows"][0]["bucket"] == "unresolved"
