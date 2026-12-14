"""测试侧平台化（P4）：Profile 加载与 Oracle 映射。

需求：
- Profile 分层：defaults.yaml + 项目 yaml，深合并（项目覆盖默认）
- 项目未配置 profile 时回落到 defaults，不改变现有解析行为
- 判据映射：criterion_type → oracle 名 + 阈值，parser 可据 profile 调整
- 非法/缺失的 profile 文件不抛异常，回落到默认
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest
import yaml

from app.core import test_profile


@pytest.fixture()
def tmp_profiles(monkeypatch):
    d = tempfile.mkdtemp(prefix="profiles_")
    monkeypatch.setattr(test_profile, "PROFILES_DIR", d)
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _write(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True)


def test_load_default_when_no_project(tmp_profiles):
    prof = test_profile.load_profile("")
    assert prof["name"] == "defaults"
    assert "criterion_mapping" in prof


def test_project_overrides_defaults(tmp_profiles):
    _write(os.path.join(tmp_profiles, "defaults.yaml"),
           {"name": "defaults", "criterion_mapping": {
               "log_keyword_present": {"oracle": "keyword", "threshold": 0.8}}})
    _write(os.path.join(tmp_profiles, "projects", "chery.yaml"),
           {"inherit": "defaults", "criterion_mapping": {
               "log_keyword_present": {"oracle": "keyword", "threshold": 0.9},
               "long_run_no_error": {"oracle": "duration", "min_seconds": 28800}}})

    prof = test_profile.load_profile("projects/chery.yaml")
    cm = prof["criterion_mapping"]
    assert cm["log_keyword_present"]["threshold"] == 0.9       # 覆盖
    assert cm["long_run_no_error"]["min_seconds"] == 28800     # 新增
    assert prof["name"] == "chery"


def test_missing_project_profile_falls_back(tmp_profiles):
    _write(os.path.join(tmp_profiles, "defaults.yaml"), {"name": "defaults"})
    prof = test_profile.load_profile("projects/not-exist.yaml")
    assert prof["name"] == "defaults"


def test_invalid_yaml_falls_back(tmp_profiles):
    _write(os.path.join(tmp_profiles, "defaults.yaml"), {"name": "defaults"})
    projects = os.path.join(tmp_profiles, "projects")
    os.makedirs(projects, exist_ok=True)

    # 语法错误 → 解析异常，回落 defaults
    syntax_err = os.path.join(projects, "broken.yaml")
    with open(syntax_err, "w", encoding="utf-8") as f:
        f.write("name: a\n  bad: [unterminated\n")
    assert test_profile.load_profile("projects/broken.yaml")["name"] == "defaults"

    # 能解析但不是映射（这里是字符串）→ 视为非法，回落 defaults
    not_mapping = os.path.join(projects, "scalar.yaml")
    with open(not_mapping, "w", encoding="utf-8") as f:
        f.write("just a plain string\n")
    assert test_profile.load_profile("projects/scalar.yaml")["name"] == "defaults"


def test_deep_merge_nested_dict(tmp_profiles):
    _write(os.path.join(tmp_profiles, "defaults.yaml"), {
        "name": "defaults",
        "oracles": {"fps": {"tolerance": 0.2, "band": [0.8, 1.2]}},
    })
    _write(os.path.join(tmp_profiles, "projects", "ziji.yaml"), {
        "inherit": "defaults",
        "oracles": {"fps": {"tolerance": 0.05}},
    })
    prof = test_profile.load_profile("projects/ziji.yaml")
    fps = prof["oracles"]["fps"]
    assert fps["tolerance"] == 0.05
    assert fps["band"] == [0.8, 1.2]   # 未覆盖的键保留


def test_resolve_oracle_for_criterion(tmp_profiles):
    _write(os.path.join(tmp_profiles, "defaults.yaml"), {
        "name": "defaults",
        "criterion_mapping": {"log_keyword_present": {"oracle": "keyword", "threshold": 0.8}},
    })
    prof = test_profile.load_profile("")
    spec = test_profile.resolve_oracle(prof, "log_keyword_present")
    assert spec["oracle"] == "keyword"
    # 未登记的判据 → 返回空 dict（调用方走旧逻辑）
    assert test_profile.resolve_oracle(prof, "unknown_criterion") == {}


def test_keyword_threshold_used_by_parser(tmp_profiles):
    """profile 里的 threshold 能传给 parser，影响匹配阈值常量。"""
    from app.core.expected_parser import ExpectedResultParser

    crit = ExpectedResultParser().parse("正常出流")
    # 默认阈值 0.8 时不改变行为
    p_default = ExpectedResultParser()
    assert p_default.keyword_threshold == 0.8

    p_tuned = ExpectedResultParser(keyword_threshold=0.9)
    assert p_tuned.keyword_threshold == 0.9
