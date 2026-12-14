"""Phase 5：dry-run 的测试。
"""
from __future__ import annotations

from app.core import dry_run


def test_extract_keywords_from_quoted_text():
    text = "运行后日志应输出「IMX728_OVP」与「sensor ok」"
    kws = dry_run.extract_expected_keywords(text)
    assert "IMX728_OVP" in kws
    assert "sensor ok" in kws


def test_extract_keywords_english_tokens():
    text = "camera stream starts and frame counter advances"
    kws = dry_run.extract_expected_keywords(text)
    assert "camera" in kws
    assert "stream" in kws


def test_extract_keywords_failure_text_returns_empty():
    assert dry_run.extract_expected_keywords("命令执行失败，出现 error") == []


def test_extract_keywords_empty():
    assert dry_run.extract_expected_keywords("") == []
    assert dry_run.extract_expected_keywords(None) == []


def test_synthesize_contains_keywords_and_exit_code():
    case = {"expected_result": "日志包含「frame ok」"}
    out = dry_run.synthesize_output(case)
    assert "frame ok" in out
    assert "exit code 0" in out


def test_synthesize_without_keywords_has_placeholder():
    out = dry_run.synthesize_output({"expected_result": ""})
    assert "placeholder" in out


def test_build_report_counts_buckets():
    cases = [
        {"case_key": "k1", "case_id": "C1", "description": "a"},
        {"case_key": "k2", "case_id": "C2", "description": "b"},
        {"case_key": "k3", "case_id": "C3", "description": "c"},
    ]
    results = [
        {"case_key": "k1", "status": "Pass", "match_reason": "ok"},
        {"case_key": "k2", "status": "Unresolved", "match_reason": "缺命令"},
        {"case_key": "k3", "status": "HwMismatch", "hardware_reason": "soc 不符"},
    ]
    report = dry_run.build_contract_report(cases, results)
    assert report["total"] == 3
    assert report["auto"] == 1
    assert report["unresolved"] == 1
    assert report["hw_mismatch"] == 1
    assert report["ok"] is True


def test_build_report_flags_no_results():
    report = dry_run.build_contract_report([{"case_key": "k1"}], [])
    assert report["ok"] is False
    assert any("没有产出" in p for p in report["problems"])


def test_build_report_flags_no_auto():
    report = dry_run.build_contract_report(
        [{"case_key": "k1"}],
        [{"case_key": "k1", "status": "Unresolved", "match_reason": "x"}],
    )
    assert report["auto"] == 0
    assert any("自动判定" in p for p in report["problems"])


def test_build_report_empty_cases_ok():
    report = dry_run.build_contract_report([], [])
    assert report["total"] == 0
    assert report["ok"] is True


def test_build_report_passes_through_layers():
    report = dry_run.build_contract_report(
        [], [], profile_layers=["defaults.yaml"], board_name="imx728",
        skipped=[{"path": "boards/x.yaml", "reason": "非法"}],
    )
    assert report["profile_layers"] == ["defaults.yaml"]
    assert report["board"] == "imx728"
    assert report["skipped"][0]["reason"] == "非法"
