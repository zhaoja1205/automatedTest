"""Phase 0：Profile 只读校验（profile_schema）。

需求（见 docs/platform_profile_plan.md §3.1 / Phase 0）：
- 列表：枚举 runtime/profiles 下的 defaults.yaml、projects/*.yaml、boards/*.yaml
- 校验结果分三级：error（阻断）、warning（不阻断）、info
- error：YAML 语法错 / 顶层不是映射 / criterion_mapping 条目的 oracle 不在已知集合 /
  阈值越界（如 threshold 不在 [0, 1]）/ 未知顶层键不报 error
- warning：未知顶层键、未知 oracle 参数键、缺失的 inherit 目标
- 缺失文件 / 非法路径 → 404 语义（返回 None 或抛 FileNotFoundError）
- 合并预览：defaults + 板卡（如有）+ 项目，深合并后返回，并记录每个键来自哪一层
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml

from app.core import profile_schema


@pytest.fixture()
def tmp_profiles(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_schema_")
    monkeypatch.setattr(profile_schema, "PROFILES_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _write(root: str, rel: str, data) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            yaml.safe_dump(data, f, allow_unicode=True)


def _codes(result: dict, level: str) -> list[str]:
    return [i["code"] for i in result["issues"] if i["level"] == level]


# ---------- 枚举 ----------

def test_list_profiles_empty_dir(tmp_profiles):
    result = profile_schema.list_profiles()
    assert result == {"defaults": None, "projects": [], "boards": []}


def test_list_profiles_finds_three_layers(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults"})
    _write(tmp_profiles, "projects/chery.yaml", {"name": "chery"})
    _write(tmp_profiles, "projects/ziji.yaml", {"name": "ziji"})
    _write(tmp_profiles, "boards/imx728.yaml", {"name": "imx728"})

    result = profile_schema.list_profiles()
    assert result["defaults"] == "defaults.yaml"
    assert result["projects"] == ["projects/chery.yaml", "projects/ziji.yaml"]
    assert result["boards"] == ["boards/imx728.yaml"]


def test_list_profiles_ignores_hidden_and_non_yaml(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults"})
    _write(tmp_profiles, "projects/_draft.yaml", {"name": "draft"})
    _write(tmp_profiles, "projects/.hidden.yaml", {"name": "hidden"})
    _write(tmp_profiles, "projects/notes.txt", "hello")
    os.makedirs(os.path.join(tmp_profiles, "projects", "nested"), exist_ok=True)

    result = profile_schema.list_profiles()
    assert result["projects"] == []


# ---------- 单文件校验 ----------

def test_validate_valid_project_profile(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {
        "name": "defaults",
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.8}},
    })
    _write(tmp_profiles, "projects/chery.yaml", {
        "inherit": "defaults",
        "name": "chery",
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.7}},
        "oracles": {"fps": {"tolerance": 0.1}},
    })

    result = profile_schema.validate_file("projects/chery.yaml")
    assert result["ok"] is True
    assert _codes(result, "error") == []
    assert result["layer"] == "projects"
    assert result["name"] == "chery"


def test_validate_missing_file_raises(tmp_profiles):
    with pytest.raises(FileNotFoundError):
        profile_schema.validate_file("projects/not-exist.yaml")


def test_validate_rejects_path_escape(tmp_profiles):
    for bad in ["../etc/passwd.yaml", "projects/../../x.yaml", "/etc/passwd"]:
        with pytest.raises(ValueError):
            profile_schema.validate_file(bad)


def test_validate_unknown_layer_raises(tmp_profiles):
    with pytest.raises(ValueError):
        profile_schema.validate_file("whatever/foo.yaml")


def test_validate_yaml_syntax_error(tmp_profiles):
    _write(tmp_profiles, "projects/broken.yaml", "name: a\n  bad: [unterminated\n")
    result = profile_schema.validate_file("projects/broken.yaml")
    assert result["ok"] is False
    assert "yaml_syntax" in _codes(result, "error")


def test_validate_top_level_not_mapping(tmp_profiles):
    _write(tmp_profiles, "projects/scalar.yaml", "just a string\n")
    result = profile_schema.validate_file("projects/scalar.yaml")
    assert result["ok"] is False
    assert "top_level_not_mapping" in _codes(result, "error")


def test_validate_unknown_oracle_is_error(tmp_profiles):
    _write(tmp_profiles, "projects/bad_oracle.yaml", {
        "name": "bad",
        "criterion_mapping": {"log_keyword_present": {"oracle": "telepathy"}},
    })
    result = profile_schema.validate_file("projects/bad_oracle.yaml")
    assert result["ok"] is False
    errs = _codes(result, "error")
    assert "unknown_oracle" in errs
    issue = next(i for i in result["issues"] if i["code"] == "unknown_oracle")
    assert issue["path"] == "criterion_mapping.log_keyword_present.oracle"


def test_validate_threshold_out_of_range(tmp_profiles):
    for bad in (1.5, -0.1):
        _write(tmp_profiles, "projects/t.yaml", {
            "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": bad}},
        })
        result = profile_schema.validate_file("projects/t.yaml")
        assert result["ok"] is False
        assert "threshold_out_of_range" in _codes(result, "error")


def test_validate_threshold_boundaries_accepted(tmp_profiles):
    for good in (0, 0.0, 1, 1.0):
        _write(tmp_profiles, "projects/t.yaml", {
            "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": good}},
        })
        result = profile_schema.validate_file("projects/t.yaml")
        assert result["ok"] is True, result["issues"]


def test_validate_threshold_wrong_type(tmp_profiles):
    _write(tmp_profiles, "projects/t.yaml", {
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": "high"}},
    })
    result = profile_schema.validate_file("projects/t.yaml")
    assert result["ok"] is False
    assert "threshold_not_number" in _codes(result, "error")


def test_validate_unknown_top_level_key_is_warning(tmp_profiles):
    _write(tmp_profiles, "projects/w.yaml", {
        "name": "w",
        "future_section": {"anything": 1},
    })
    result = profile_schema.validate_file("projects/w.yaml")
    assert result["ok"] is True
    assert "unknown_top_level_key" in _codes(result, "warning")


def test_validate_unknown_entry_key_outside_known_tables(tmp_profiles):
    """criterion_mapping 里出现未知判据类型只警告（调用方走旧逻辑）。"""
    _write(tmp_profiles, "projects/u.yaml", {
        "criterion_mapping": {"brand_new_criterion": {"oracle": "keyword"}},
    })
    result = profile_schema.validate_file("projects/u.yaml")
    assert result["ok"] is True
    assert "unknown_criterion_type" in _codes(result, "warning")


def test_validate_issue_has_path_and_lineno(tmp_profiles):
    _write(tmp_profiles, "projects/p.yaml", {"criterion_mapping": {"x": {"oracle": "nope"}}})
    result = profile_schema.validate_file("projects/p.yaml")
    for issue in result["issues"]:
        assert set(issue) >= {"level", "code", "message", "path"}
        assert issue["path"] == "" or "." in issue["path"] or issue["path"].startswith(("criterion_mapping", "oracles", "inherit", "unknown"))


def test_validate_missing_inherit_target_is_warning(tmp_profiles):
    _write(tmp_profiles, "projects/i.yaml", {"inherit": "defaults_not_here"})
    result = profile_schema.validate_file("projects/i.yaml")
    assert result["ok"] is True
    assert "inherit_target_missing" in _codes(result, "warning")


# ---------- 合并预览 ----------

def test_resolve_preview_merges_defaults_and_project(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {
        "name": "defaults",
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.8}},
        "oracles": {"fps": {"tolerance": 0.2}},
    })
    _write(tmp_profiles, "projects/chery.yaml", {
        "name": "chery",
        "criterion_mapping": {"log_keyword_present": {"threshold": 0.7}},
    })

    preview = profile_schema.resolve_preview("projects/chery.yaml", board="")
    assert preview["merged"]["criterion_mapping"]["log_keyword_present"]["threshold"] == 0.7
    assert preview["merged"]["criterion_mapping"]["log_keyword_present"]["oracle"] == "keyword"
    assert preview["merged"]["oracles"]["fps"]["tolerance"] == 0.2
    # 追溯来源
    origins = preview["origins"]
    assert origins["criterion_mapping.log_keyword_present.threshold"] == "projects/chery.yaml"
    assert origins["criterion_mapping.log_keyword_present.oracle"] == "defaults.yaml"
    assert origins["oracles.fps.tolerance"] == "defaults.yaml"


def test_resolve_preview_with_board(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults", "oracles": {"fps": {"tolerance": 0.2}}})
    _write(tmp_profiles, "boards/imx728.yaml", {"name": "imx728", "oracles": {"fps": {"stable_min": 25}}})
    _write(tmp_profiles, "projects/chery.yaml", {"name": "chery", "board": "boards/imx728.yaml"})

    preview = profile_schema.resolve_preview("projects/chery.yaml")
    assert preview["layers"] == ["defaults.yaml", "boards/imx728.yaml", "projects/chery.yaml"]
    assert preview["merged"]["oracles"]["fps"]["stable_min"] == 25
    assert preview["merged"]["oracles"]["fps"]["tolerance"] == 0.2
    assert preview["origins"]["oracles.fps.stable_min"] == "boards/imx728.yaml"


def test_resolve_preview_skips_invalid_layer_and_records(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults"})
    _write(tmp_profiles, "projects/bad.yaml", "name: a\n  bad: [\n")

    preview = profile_schema.resolve_preview("projects/bad.yaml")
    assert preview["merged"]["name"] == "defaults"
    assert preview["skipped"]
    assert preview["skipped"][0]["path"] == "projects/bad.yaml"
    assert preview["skipped"][0]["reason"]


def test_resolve_preview_empty_profile_is_defaults(tmp_profiles):
    _write(tmp_profiles, "defaults.yaml", {"name": "defaults", "criterion_mapping": {"x": {"oracle": "keyword"}}})
    preview = profile_schema.resolve_preview("")
    assert preview["merged"]["name"] == "defaults"
    assert preview["layers"] == ["defaults.yaml"]


# ---------- 描库 ----------

def test_known_oracles_includes_builtins(tmp_profiles):
    oracles = profile_schema.known_oracles()
    for name in ("keyword", "absent", "return_code", "file", "duration", "loop", "numeric"):
        assert name in oracles
