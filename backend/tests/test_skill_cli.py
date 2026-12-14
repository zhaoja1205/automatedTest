"""Phase 4：Skill 薄封装的 CLI 契约测试。

只验证参数解析与输出结构，业务正确性由 app/core 各自的测试覆盖。
"""
from __future__ import annotations

import json

import pytest
import yaml

from scripts import test_platform_cli as cli


GOOD_PROFILE = {
    "name": "sample",
    "criterion_mapping": {
        "log_keyword_present": {"oracle": "keyword", "threshold": 0.8},
        "return_code_zero": {"oracle": "return_code"},
    },
}


@pytest.fixture()
def profiles_dir(tmp_path, monkeypatch):
    from app.core import profile_schema

    root = tmp_path / "profiles"
    (root / "projects").mkdir(parents=True)
    (root / "boards").mkdir(parents=True)
    (root / "defaults.yaml").write_text(
        yaml.safe_dump({"name": "defaults", "criterion_mapping": {
            "log_keyword_present": {"oracle": "keyword", "threshold": 0.8}}},
            allow_unicode=True), encoding="utf-8")
    (root / "projects" / "good.yaml").write_text(
        yaml.safe_dump(GOOD_PROFILE, allow_unicode=True), encoding="utf-8")
    (root / "projects" / "bad.yaml").write_text(
        yaml.safe_dump({"name": "bad", "criterion_mapping": {
            "log_keyword_present": {"oracle": "nonsense_xyz"}}}, allow_unicode=True),
        encoding="utf-8")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", str(root))
    return root


def test_check_good_exit_zero(profiles_dir, capsys):
    code = cli.main(["check", "--profile", "projects/good.yaml"])
    assert code == 0
    assert "[OK]" in capsys.readouterr().out


def test_check_bad_exit_one(profiles_dir, capsys):
    code = cli.main(["check", "--profile", "projects/bad.yaml"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAILED" in out


def test_check_missing_file_exit_two(profiles_dir, capsys):
    code = cli.main(["check", "--profile", "projects/nope.yaml"])
    assert code == 2
    assert "不存在" in capsys.readouterr().err


def test_check_json_reports_pending_fields(profiles_dir, capsys):
    (profiles_dir / "projects" / "pending.yaml").write_text(
        yaml.safe_dump({**GOOD_PROFILE, "host": cli.PENDING_MARK}, allow_unicode=True),
        encoding="utf-8")
    cli.main(["check", "--profile", "projects/pending.yaml", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["pending_fields"] == ["host"]


def test_diff_lists_origins(profiles_dir, capsys):
    cli.main(["diff", "--profile", "projects/good.yaml", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert "defaults.yaml" in payload["layers"]
    assert payload["origins"]["name"] == "projects/good.yaml"


def test_diff_prints_layers(profiles_dir, capsys):
    cli.main(["diff", "--profile", "projects/good.yaml"])
    out = capsys.readouterr().out
    assert "defaults.yaml" in out
    assert "projects/good.yaml" in out


def test_gen_criteria_without_cases_warns(capsys):
    cli.main(["gen-criteria", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["draft"]["total_cases"] == 0
    assert payload["warnings"]


def test_parser_requires_command():
    with pytest.raises(SystemExit):
        cli.main([])
